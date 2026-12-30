#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run with the patched kernel tree as argument. No hardware access."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]) / 'drivers/net/ethernet/zte/zx279133-mac.c'
text = src.read_text()
start = text.index('static int zx279132_fttr_power_down(')
stop = text.index('\n}', text.index('void zx279132_fttr_lane_stop(', start))
code = text[start:stop + 2]

model = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>

typedef uint32_t u32;
#define __iomem
#define BIT(n) (1U << (n))
#define PHY_MODE_ETHERNET 1
#define PHY_INTERFACE_MODE_2500BASEX 2
#define ZX279133_XMAC0_BASE 0x100
#define ZX279133_XMAC_RX_CTRL 0x10
#define ZX279133_XMAC_TX_CTRL 0x14
#define ZX279133_XMAC_ENABLE 1
#define ZX279133_SYS_SOFT_RESET 0x20
#define dev_warn(...) ((void)0)
#define dev_info(...) ((void)0)
#define usleep_range(a,b) ((void)0)
struct device { struct device *bus, *parent; };
struct zx279133_eth {
    struct device *fttr_pcs;
    bool fttr_lane_active, fttr_serdes_powered;
    int xmac_lock, fttr_serdes;
    void *base;
};
static u32 regs[0x40000 / 4];
static int fail, power, runtime, gate, locked, off_error;
static int phy_set_mode_ext(int phy, int mode, int speed)
{
    assert(!power && !phy && mode == 1 && speed == 2);
    return fail == 1 ? -EINVAL : 0;
}
static int phy_power_on(int phy)
{
    assert(!phy && !power);
    if (fail == 2) return -EIO;
    power++;
    return 0;
}
static int phy_power_off(int phy)
{
    assert(!phy && power == 1 && !runtime && !locked);
    if (off_error) return -EIO;
    power--;
    return 0;
}
static int pm_runtime_resume_and_get(struct device *p)
{
    assert(p && power && !runtime);
    if (fail == 3) return -EIO;
    return runtime++;
}
static void pm_runtime_put_sync(struct device *p)
{
    assert(p && runtime == 1 && !locked);
    runtime--;
}
static void mutex_lock(int *p) { assert(p && !locked); locked++; }
static void mutex_unlock(int *p) { assert(p && locked && !gate); locked--; }
static u32 readl(u32 *p) { assert(locked && runtime); return *p; }
static void writel(u32 v, u32 *p) { assert(locked && runtime); *p = v; }
static int zx279133_nppt_gate_get(struct zx279133_eth *e, u32 mask)
{
    assert(e && locked && !gate && mask == BIT(4));
    gate++;
    return 17;
}
static void zx279133_nppt_gate_put(struct zx279133_eth *e, u32 old)
{
    assert(e && locked && gate && old == 17);
    gate--;
}
static int zx279133_xpcs_2500basex_quirk(struct device *d, bool chip, bool strict)
{
    assert(d && chip && strict && gate && power && runtime);
    return fail == 4 ? -ETIMEDOUT : 0;
}
static void zx279132_fttr_xmac0_program(struct zx279133_eth *e)
{
    assert(e && gate && runtime);
    if (fail == 5) regs[0x110 / 4] = 1;
}
'''
tests = r'''
int main(void)
{
    struct device d = { .bus = &d, .parent = &d };
    struct zx279133_eth e = { .base = regs, .fttr_pcs = &d };

    for (fail = 1; fail <= 5; fail++) {
        assert(zx279132_fttr_lane_start(&e) < 0);
        assert(!(regs[0x110 / 4] & 1) && !(regs[0x114 / 4] & 1));
        assert(!runtime && !power && !gate && !locked && !e.fttr_lane_active);
    }
    fail = 0;
    assert(!zx279132_fttr_lane_start(&e));
    assert(!zx279132_fttr_lane_start(&e));
    assert(runtime == 1 && power == 1 && e.fttr_lane_active);
    off_error = 1;
    zx279132_fttr_lane_stop(&e);
    assert(!runtime && power && !e.fttr_lane_active);
    assert(zx279132_fttr_lane_start(&e) == -EIO);
    off_error = 0;
    assert(!zx279132_fttr_lane_start(&e));
    zx279132_fttr_lane_stop(&e);
    zx279132_fttr_lane_stop(&e);
    assert(!runtime && !power && !gate && !locked && !e.fttr_lane_active);
}
'''
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'test'
    subprocess.run([os.getenv('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra',
                    '-Werror', '-x', 'c', '-', '-o', exe], check=True,
                   input=model + code + tests, text=True)
    subprocess.run([exe], check=True)
print('FTTR lane lifecycle passed')
