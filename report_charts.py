"""Approved strategy and rebalance-table presentation."""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any
from ledger_core import SGT
CJK_REGULAR = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
CJK_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
TABLE_MAX_ROWS = 14

def signed_pct(x: Decimal, digits: int = 2) -> str:
    pct = x * 100
    q = Decimal("1").scaleb(-digits)
    v = pct.quantize(q)
    return f"{v:+.{digits}f}%"



def action_cn(old: Decimal, qty: Decimal) -> str:
    new = old + qty
    if old == 0 and qty < 0:
        return "开空"
    if old == 0 and qty > 0:
        return "开多"
    if old < 0 and qty < 0:
        return "加空"
    if old < 0 and qty > 0 and new <= 0:
        return "减空"
    if old < 0 and new > 0:
        return "空翻多"
    if old > 0 and qty > 0:
        return "加多"
    if old > 0 and qty < 0 and new >= 0:
        return "减多"
    if old > 0 and new < 0:
        return "多翻空"
    return "调仓"



def _font(bold: bool = False):
    from matplotlib import font_manager

    path = CJK_BOLD if bold else CJK_REGULAR
    return font_manager.FontProperties(fname=path)


def _apply_tick_font(ax, fp) -> None:
    for lab in ax.get_xticklabels() + ax.get_yticklabels():
        lab.set_fontproperties(fp)



def plot_paper_vs_btc(
    curve: list[dict[str, Any]],
    marks: list[dict[str, Any]],
    dests: list[Path],
    origin: dict[str, Any],
) -> None:
    """Render live-period returns and signed BTC holdings; marks are unused."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter, MaxNLocator

    fp, fpb = _font(False), _font(True)
    fp.set_size(14)
    fig = plt.figure(figsize=(10.8, 12), dpi=100, facecolor="#F7F9FC")
    ax = fig.add_axes([0.13, 0.23, 0.73, 0.53])
    ax.set_facecolor("#FFFFFF")
    pos_ax = ax.twinx()
    pos_ax.set_zorder(0)
    ax.set_zorder(1)
    ax.patch.set_visible(False)
    xs = [p["dt"] for p in curve]
    strategy_color, btc_color, pos_color = "#205CCD", "#C47B17", "#748C87"
    ax.plot(xs, [float(p["ret"] * 100) for p in curve], color=strategy_color,
            lw=3.5, label="策略累计收益")
    ax.plot(xs, [float(p["btc_ret"] * 100) for p in curve], color=btc_color,
            lw=3.5, label="BTC 累计涨跌")
    steps = origin["position_points"]
    px, py = zip(*[(dt, float(qty)) for dt, qty in steps])
    pos_ax.step(px, py, where="post", color=pos_color, lw=2,
                label="仓位（BTC，负为空）")
    pos_ax.set_ylim(min(0, min(py)) - max(0.1, max(map(abs, py)) * 0.15),
                    max(0, max(py)) + max(0.1, max(map(abs, py)) * 0.15))
    pos_ax.set_ylabel("仓位（BTC）", fontproperties=fp, fontsize=15, color="#536C66")
    pos_ax.yaxis.set_major_locator(MaxNLocator(6))
    ax.axhline(0, color="#A7B1C0", lw=1, ls="--")
    ax.set_ylabel("累计收益", fontproperties=fp, fontsize=15)
    ax.yaxis.set_major_formatter(PercentFormatter(xmax=100, decimals=0))
    ax.yaxis.set_major_locator(MaxNLocator(6))
    ax.set_xlim(xs[0], xs[-1] if xs[-1] > xs[0] else xs[0] + timedelta(hours=1))
    ax.grid(axis="y", color="#DFE5ED", lw=0.8)
    first_midnight = xs[0].replace(hour=0, minute=0, second=0, microsecond=0)
    span_days = (xs[-1].date() - first_midnight.date()).days
    step_days = 2
    ticks = [first_midnight + timedelta(days=i) for i in range(0, span_days + 1, step_days)]
    ax.set_xlim(first_midnight, xs[-1])
    ax.set_xticks(ticks)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d", tz=SGT))
    for axis in (ax, pos_ax):
        axis.spines["top"].set_visible(False)
        for spine in axis.spines.values():
            spine.set_color("#D3DBE5")
        axis.tick_params(axis="both", length=0, pad=10, labelsize=14)
        _apply_tick_font(axis, fp)
    handles, labels = ax.get_legend_handles_labels()
    ph, pl = pos_ax.get_legend_handles_labels()
    fig.legend(handles + ph, labels + pl, loc="upper left", bbox_to_anchor=(0.12, 0.875),
               frameon=False, prop=fp, labelspacing=0.7)
    fig.text(0.12, 0.95, "策略 vs BTC", fontproperties=fpb, fontsize=29, color="#172B46")
    fig.text(0.12, 0.91, f"起点 {origin['dt']:%Y-%m-%d %H:%M} · 新加坡时间", fontproperties=fp,
             fontsize=16, color="#627086")
    fig.text(0.5, 0.17, f"截至 {xs[-1]:%Y-%m-%d %H:%M} SGT · 自 {origin['dt']:%m-%d} 起累计",
             ha="center", fontproperties=fp, fontsize=14, color="#627086")
    last = curve[-1]
    fig.text(0.12, 0.11, f"策略  {signed_pct(last['ret'], 2)}", fontproperties=fpb,
             fontsize=23, color=strategy_color)
    fig.text(0.58, 0.11, f"BTC  {signed_pct(last['btc_ret'], 2)}", fontproperties=fpb,
             fontsize=23, color=btc_color)
    fig.text(0.5, 0.055, origin.get("position_caption", "小时收益 · 每日 10:00 SGT 调仓 · 非投资建议"),
             ha="center", fontproperties=fp, fontsize=12, color="#627086")
    for path in dests:
        fig.savefig(path, dpi=100, facecolor=fig.get_facecolor())
    plt.close(fig)



def capital_amount(value):
    return f"{Decimal(value).quantize(Decimal('1'), rounding=ROUND_HALF_UP):,}"


def capital_caption(initial_capital, current_capital, end, rebalance_at=None):
    timing = f'{end:%m-%d %H:%M} 调仓后' if rebalance_at == end else f'{end:%m-%d %H:%M} 盯市后'
    if rebalance_at is not None and rebalance_at != end:
        timing += f'；{rebalance_at:%H:%M} 调仓'
    return (f'初始资金 {capital_amount(initial_capital)} USDC ｜ '
            f'当前总资金 {capital_amount(current_capital)} USDC（{timing}）')


def render_table(rows, dest, end, *, initial_capital, current_capital, rebalance_at=None):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fp=_font(); fb=_font(True)
    fig=plt.figure(figsize=(12,11.6),dpi=140,facecolor='#F7F9FC')
    ax=fig.add_axes([.035,.16,.93,.665]); ax.axis('off')
    fig.text(.04,.938,'调仓记录',fontproperties=fb,fontsize=26,color='#172B46')
    fig.text(.04,.895,capital_caption(initial_capital,current_capital,end,rebalance_at),
             fontproperties=fb,fontsize=15,color='#172B46')
    fig.text(.04,.855,'11-19 起 · 每日 10:00 SGT 调仓 · 延迟按实际时点 · 数量单位 BTC',fontproperties=fp,fontsize=13)
    keys=['日期','当日调仓（方向、数量 BTC、成交价）','收盘仓位（BTC）','总资金','当日收益 %','策略累计 %','BTC 累计 %']
    # Limit only the image; retain all rows and their order in the source/CSV.
    visible_rows = sorted(rows, key=lambda row: row['日期'], reverse=True)[:TABLE_MAX_ROWS]
    data=[]
    for r in visible_rows:
        vals=[r[k] for k in keys]; vals[0]=vals[0][5:]; vals[1]=vals[1].replace(' @ ','\n@ '); data.append(vals)
    tab=ax.table(cellText=data,colLabels=['日期','当日调仓\nBTC / 成交价','收盘仓位\nBTC','总资金\nUSDC','当日\n收益 %','策略\n累计 %','BTC\n累计 %'],colWidths=[.09,.225,.125,.15,.135,.14,.135],cellLoc='center',bbox=[0,0,1,1])
    tab.auto_set_font_size(False)
    for (i,j),cell in tab.get_celld().items():
        cell.set_edgecolor('#DFE5ED'); cell.get_text().set_fontproperties(fb if i==0 else fp); cell.get_text().set_fontsize(13)
        cell.set_facecolor('#E6EDF8' if i==0 else ('#FFFFFF' if i%2 else '#F1F5FA'))
        if i and j==3: cell.get_text().set_fontproperties(fb); cell.get_text().set_fontsize(13)
        if i and j>=4: cell.get_text().set_color('#205CCD' if j<6 else '#A46516')
    if len(rows) > len(visible_rows):
        fig.text(.5,.132,'更早记录略（仅展示最近 14 天）',ha='center',fontproperties=fp,fontsize=12,color='#627086')
    fig.text(.5,.098,'总资金：调仓后权益；无调仓日按收盘盯市，末日截至图示时点。',ha='center',fontproperties=fp,fontsize=12,color='#627086')
    fig.text(.5,.062,f'截至 {end:%Y-%m-%d %H:%M} SGT；首日从 10:00 起，完整日截至次日 00:00。',ha='center',fontproperties=fp,fontsize=12,color='#627086')
    fig.text(.5,.026,'非投资建议',ha='center',fontproperties=fp,fontsize=12,color='#627086')
    fig.savefig(dest,facecolor=fig.get_facecolor()); plt.close(fig)
