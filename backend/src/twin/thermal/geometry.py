"""Quantities derived from geometry.yaml for the 1D model (SI units).

The Bell-Delaware quantities follow Taborek's method as given in the Heat Exchanger Design
Handbook (HEDH, section 3.3.2) and reproduced in Thulukkanam, *Heat Exchanger Design
Handbook*, 2nd ed., chapter 4, with that book's symbols (Ds, Dotl, Dctl, Ltp, Lpp, Sm, ...).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from twin.config import Geometry

# Effective tube pitch for the cross-flow area, and the tube-row spacing in the flow direction,
# as multiples of the tube pitch Ltp (Taborek; Thulukkanam table 4.2).
PITCH_EFFECTIVE = {30: 1.0, 45: 0.707, 90: 1.0}
PITCH_PARALLEL = {30: 0.866, 45: 0.707, 90: 1.0}


@dataclass(frozen=True)
class BellDelawareGeometry:
    """Shell-side geometry for Bell-Delaware. Lengths in m, areas in m2."""

    layout_deg: int
    do: float  # tube outer diameter
    ltp: float  # tube pitch
    ds: float  # shell inner diameter
    nt: int  # number of tubes
    nb: int  # number of baffles
    lbc: float  # central baffle spacing
    lbi: float  # inlet baffle spacing
    lbo: float  # outlet baffle spacing
    sm: float  # cross-flow area at the shell centre line
    fc: float  # fraction of tubes in pure cross flow
    fw: float  # fraction of tubes in one baffle window
    sw: float  # net window flow area
    dw: float  # window hydraulic diameter
    ntcc: float  # tube rows crossed between baffle tips
    ntcw: float  # effective tube rows crossed in one window
    rs: float  # Ssb / (Ssb + Stb)
    rlm: float  # (Ssb + Stb) / Sm
    fsbp: float  # bypass area fraction Sb / Sm
    rss: float  # sealing strip pairs / Ntcc


@dataclass(frozen=True)
class ThermalGeometry:
    segments: int
    passes: int
    length_m: float
    dx_m: float
    segment_centres_m: tuple[float, ...]
    tubes_per_pass: int
    tube_outer_diameter_m: float
    tube_inner_diameter_m: float
    tube_wall_m: float
    # per cell (one segment of one tube pass)
    cell_inner_area_m2: float
    cell_outer_area_m2: float
    cell_tube_fluid_volume_m3: float
    cell_wall_volume_m3: float
    # per shell segment
    cell_shell_fluid_volume_m3: float
    tube_flow_area_m2: float  # per pass
    shell_direction: int  # +1: shell fluid flows +x, -1: flows -x
    bell_delaware: BellDelawareGeometry

    @property
    def outer_area_m2(self) -> float:
        return self.cell_outer_area_m2 * self.segments * self.passes

    def segment_at(self, x_m: float) -> int:
        return min(self.segments - 1, max(0, int(x_m / self.dx_m)))


def bell_delaware_geometry(geometry: Geometry) -> BellDelawareGeometry:
    t = geometry.tubes
    b = geometry.baffles
    ds = geometry.shell.inner_diameter_mm / 1000.0
    do = t.outer_diameter_mm / 1000.0
    ltp = t.pitch_mm / 1000.0
    lbb = b.bundle_to_shell_clearance_mm / 1000.0
    lsb = b.shell_to_baffle_clearance_mm / 1000.0
    ltb = b.tube_to_baffle_clearance_mm / 1000.0
    lbc = b.spacing_mm / 1000.0
    bc = b.cut_percent / 100.0
    nt = t.count

    dotl = ds - lbb  # outer tube limit
    dctl = dotl - do  # diameter of the circle through the tube centres
    theta_ctl = 2.0 * math.acos(min(1.0, ds * (1.0 - 2.0 * bc) / dctl))
    theta_ds = 2.0 * math.acos(1.0 - 2.0 * bc)
    fw = theta_ctl / (2.0 * math.pi) - math.sin(theta_ctl) / (2.0 * math.pi)
    fc = 1.0 - 2.0 * fw

    ltp_eff = PITCH_EFFECTIVE[t.layout_deg] * ltp
    lpp = PITCH_PARALLEL[t.layout_deg] * ltp
    sm = lbc * (lbb + dctl / ltp_eff * (ltp - do))

    ntcc = ds / lpp * (1.0 - 2.0 * bc)
    ntcw = 0.8 / lpp * (ds * bc - (ds - dctl) / 2.0)

    ssb = math.pi * ds * (lsb / 2.0) * (1.0 - theta_ds / (2.0 * math.pi))
    stb = math.pi / 4.0 * ((do + ltb) ** 2 - do**2) * nt * (1.0 - fw)
    sb = lbc * lbb  # no pass-partition lanes modelled

    swg = (
        math.pi / 4.0 * ds**2 * (theta_ds / (2.0 * math.pi) - math.sin(theta_ds) / (2.0 * math.pi))
    )
    swt = nt * fw * math.pi * do**2 / 4.0
    sw = swg - swt
    dw = 4.0 * sw / (math.pi * do * nt * fw + ds * theta_ds)

    return BellDelawareGeometry(
        layout_deg=t.layout_deg,
        do=do,
        ltp=ltp,
        ds=ds,
        nt=nt,
        nb=b.count,
        lbc=lbc,
        lbi=b.inlet_spacing_mm / 1000.0,
        lbo=b.outlet_spacing_mm / 1000.0,
        sm=sm,
        fc=fc,
        fw=fw,
        sw=sw,
        dw=dw,
        ntcc=ntcc,
        ntcw=ntcw,
        rs=ssb / (ssb + stb) if ssb + stb > 0 else 0.0,
        rlm=(ssb + stb) / sm,
        fsbp=sb / sm,
        rss=b.sealing_strip_pairs / ntcc,
    )


def derive(geometry: Geometry) -> ThermalGeometry:
    n = geometry.segments
    passes = geometry.tubes.passes
    length = geometry.shell.length_mm / 1000.0
    dx = length / n
    d_o = geometry.tubes.outer_diameter_mm / 1000.0
    wall = geometry.tubes.wall_mm / 1000.0
    d_i = d_o - 2 * wall
    per_pass = geometry.tubes.count // passes
    ds = geometry.shell.inner_diameter_mm / 1000.0
    shell_in_x = geometry.nozzle("shell", "inlet").position_mm[0]
    shell_out_x = geometry.nozzle("shell", "outlet").position_mm[0]
    return ThermalGeometry(
        segments=n,
        passes=passes,
        length_m=length,
        dx_m=dx,
        segment_centres_m=tuple((k + 0.5) * dx for k in range(n)),
        tubes_per_pass=per_pass,
        tube_outer_diameter_m=d_o,
        tube_inner_diameter_m=d_i,
        tube_wall_m=wall,
        cell_inner_area_m2=per_pass * math.pi * d_i * dx,
        cell_outer_area_m2=per_pass * math.pi * d_o * dx,
        cell_tube_fluid_volume_m3=per_pass * math.pi / 4.0 * d_i**2 * dx,
        cell_wall_volume_m3=per_pass * math.pi / 4.0 * (d_o**2 - d_i**2) * dx,
        cell_shell_fluid_volume_m3=math.pi / 4.0 * (ds**2 - geometry.tubes.count * d_o**2) * dx,
        tube_flow_area_m2=per_pass * math.pi / 4.0 * d_i**2,
        shell_direction=1 if shell_out_x > shell_in_x else -1,
        bell_delaware=bell_delaware_geometry(geometry),
    )
