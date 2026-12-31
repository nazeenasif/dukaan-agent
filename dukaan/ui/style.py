"""Shared look for both pages: CSS plus small HTML helpers.

Anything that may contain text from a customer or the model goes through esc()
before it is put into HTML, so it can't inject markup.
"""

from html import escape
from urllib.parse import quote

import streamlit as st

CSS = """
<style>
:root {
    --dk-green: #15803d; --dk-green-dark: #14532d; --dk-orange: #ea580c;
    --dk-ink: #16241b; --dk-muted: #6b7a70; --dk-line: #dfe6dc; --dk-card: #ffffff;
}
.block-container { padding-top: 1.2rem; padding-bottom: 7rem; max-width: 780px; }
@media (max-width: 640px) {
    .block-container { padding-left: 0.8rem; padding-right: 0.8rem; }
    .dk-banner h1 { font-size: 1.45rem !important; }
}

/* ---- Banner ---- */
.dk-banner {
    position: relative; overflow: hidden; border-radius: 18px; padding: 22px 22px 20px;
    margin: 0.3rem 0 1rem; color: #fff;
    background:
        radial-gradient(circle at 88% 20%, rgba(255,255,255,0.16) 0 46px, transparent 47px),
        radial-gradient(circle at 96% 85%, rgba(250,204,21,0.35) 0 60px, transparent 61px),
        linear-gradient(135deg, #16a34a 0%, #15803d 55%, #14532d 100%);
    box-shadow: 0 10px 24px rgba(21, 128, 61, 0.22);
}
.dk-banner .eyebrow { font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase;
                      opacity: 0.85; font-weight: 700; }
.dk-banner h1 { color: #fff !important; font-size: 1.75rem !important; font-weight: 800 !important;
                margin: 0.1rem 0 0 0; padding: 0 !important; }
.dk-banner p { margin: 0.3rem 0 0 0; opacity: 0.92; font-size: 0.98rem; }
.dk-banner .pill { display: inline-block; margin-top: 0.7rem; background: rgba(255,255,255,0.18);
                   border: 1px solid rgba(255,255,255,0.35); border-radius: 999px; padding: 3px 12px;
                   font-size: 0.8rem; font-weight: 600; }

/* ---- Small text helpers and badges ---- */
.dk-muted { color: var(--dk-muted); font-size: 0.84rem; }
.dk-label { font-size: 0.72rem; letter-spacing: 0.1em; text-transform: uppercase; color: var(--dk-muted);
            font-weight: 700; margin: 0.2rem 0 0.35rem; }
.dk-badge { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.72rem;
            font-weight: 700; white-space: nowrap; }
.dk-draft     { background: #fef3c7; color: #92400e; }
.dk-pending   { background: #ffedd5; color: #9a3412; }
.dk-confirmed { background: #dcfce7; color: #166534; }
.dk-rejected  { background: #fee2e2; color: #991b1b; }
.dk-cancelled { background: #f1f5f9; color: #475569; }
.dk-low       { background: #fee2e2; color: #991b1b; }
.dk-few       { background: #ffedd5; color: #9a3412; }
.dk-ok        { background: #dcfce7; color: #166534; }

/* ---- Product cards (Streamlit containers with key "card-...") ---- */
[class*="st-key-card-"] { background: var(--dk-card); border-radius: 14px !important;
                          transition: transform .12s ease, box-shadow .12s ease; }
[class*="st-key-card-"]:hover { transform: translateY(-2px); box-shadow: 0 8px 18px rgba(22,36,27,0.08); }
.dk-prod { text-align: center; line-height: 1.25; }
.dk-prod .emoji { font-size: 2.1rem; line-height: 1; margin: 2px 0 6px; }
.dk-prod .name { font-weight: 700; font-size: 0.92rem; }
.dk-prod .unit { color: var(--dk-muted); font-size: 0.78rem; margin: 2px 0 4px; }
.dk-prod .price { font-weight: 800; color: var(--dk-green); font-size: 1rem; margin-bottom: 4px; }

/* ---- Receipt ---- */
.dk-receipt { background: #fffefb; border: 1px solid var(--dk-line); border-bottom: none;
              padding: 18px 18px 14px; position: relative; margin-bottom: 18px;
              font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
              box-shadow: 0 4px 14px rgba(22,36,27,0.06); }
.dk-receipt::after {   /* torn, zigzag bottom edge */
    content: ""; position: absolute; left: -1px; right: -1px; bottom: -12px; height: 12px;
    background:
        linear-gradient(135deg, #fffefb 50%, transparent 50%) 0 0 / 16px 12px repeat-x,
        linear-gradient(225deg, #fffefb 50%, transparent 50%) 0 0 / 16px 12px repeat-x;
}
.dk-receipt .shop { text-align: center; font-weight: 800; letter-spacing: 0.12em; text-transform: uppercase; }
.dk-receipt .meta { text-align: center; color: var(--dk-muted); font-size: 0.8rem; margin: 2px 0 8px; }
.dk-receipt .rule { border-top: 2px dashed var(--dk-line); margin: 8px 0; }
.dk-receipt .line { display: flex; justify-content: space-between; gap: 10px; font-size: 0.9rem; padding: 3px 0; }
.dk-receipt .line .sub { color: var(--dk-muted); font-size: 0.78rem; }
.dk-receipt .total { display: flex; justify-content: space-between; font-weight: 800; font-size: 1.15rem; }
.dk-receipt .total .amount { color: var(--dk-green); }
.dk-receipt .thanks { text-align: center; color: var(--dk-muted); font-size: 0.8rem; margin-top: 8px; }
.dk-receipt .r { text-align: right; white-space: nowrap; }

/* ---- Order progress ---- */
.dk-steps { display: flex; align-items: flex-start; margin: 4px 0 12px; }
.dk-step { flex: 1; text-align: center; position: relative; font-size: 0.76rem; color: var(--dk-muted); }
.dk-step .dot { width: 26px; height: 26px; border-radius: 50%; margin: 0 auto 4px; display: flex;
                align-items: center; justify-content: center; font-weight: 800; font-size: 0.8rem;
                background: #e5ebe3; color: var(--dk-muted); position: relative; z-index: 1; }
.dk-step:not(:last-child)::after { content: ""; position: absolute; top: 13px; left: 50%; width: 100%;
                                   height: 3px; background: #e5ebe3; }
.dk-step.done .dot { background: var(--dk-green); color: #fff; }
.dk-step.done:not(:last-child)::after { background: var(--dk-green); }
.dk-step.active .dot { background: var(--dk-orange); color: #fff; box-shadow: 0 0 0 4px #ffedd5; }
.dk-step.active { color: var(--dk-ink); font-weight: 700; }
.dk-step.failed .dot { background: #dc2626; color: #fff; }
.dk-step.failed { color: #991b1b; font-weight: 700; }

/* ---- Tables (owner page) ---- */
.dk-table { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
.dk-table th { text-align: left; font-size: 0.7rem; letter-spacing: 0.08em; text-transform: uppercase;
               color: var(--dk-muted); padding: 6px 4px; border-bottom: 1px solid var(--dk-line); }
.dk-table td { padding: 8px 4px; border-bottom: 1px solid var(--dk-line); vertical-align: middle; }
.dk-table .r { text-align: right; white-space: nowrap; }
.dk-bar { height: 8px; border-radius: 999px; background: #e5ebe3; overflow: hidden; min-width: 80px; }
.dk-bar > span { display: block; height: 100%; border-radius: 999px; }

/* ---- Owner metric tiles ---- */
[data-testid="stMetric"] { background: var(--dk-card); border: 1px solid var(--dk-line); border-radius: 14px;
                           padding: 12px 16px; box-shadow: 0 2px 8px rgba(22,36,27,0.04); }
[data-testid="stMetricLabel"] p { font-size: 0.75rem; letter-spacing: 0.06em; text-transform: uppercase;
                                  color: var(--dk-muted); font-weight: 700; }
[data-testid="stMetricValue"] { font-size: 1.7rem; font-weight: 800; white-space: nowrap; }
[data-testid="stMetricValue"] > div { overflow: visible; text-overflow: clip; }

/* ---- Author watermark and footer ---- */
.dk-watermark { position: fixed; inset: 0; z-index: 999990; pointer-events: none;
                background-repeat: repeat; user-select: none; }
.dk-footer { text-align: center; color: var(--dk-muted); font-size: 0.78rem; margin: 2.5rem 0 0.5rem;
             padding-top: 0.8rem; border-top: 1px solid var(--dk-line); }

/* Comfortable tap targets */
.stButton button, .stFormSubmitButton button { min-height: 2.6rem; font-weight: 700; }
</style>
"""

STATUS_LABELS = {
    "draft": ("Draft", "dk-draft"),
    "pending_approval": ("Pending approval", "dk-pending"),
    "confirmed": ("Confirmed", "dk-confirmed"),
    "rejected": ("Rejected", "dk-rejected"),
    "cancelled": ("Cancelled", "dk-cancelled"),
}


def esc(value):
    return escape(str(value))


def money(rupees):
    return f"Rs {rupees:,}"


def badge(text, css_class):
    return f'<span class="dk-badge {css_class}">{esc(text)}</span>'


def status_badge(status):
    label, css_class = STATUS_LABELS.get(status, (status, "dk-cancelled"))
    return badge(label, css_class)


def html(markup):
    st.markdown(markup, unsafe_allow_html=True)


def banner(eyebrow, title, subtitle, pill=None):
    pill_html = f'<div class="pill">{esc(pill)}</div>' if pill else ""
    html(f'<div class="dk-banner"><div class="eyebrow">{esc(eyebrow)}</div><h1>{esc(title)}</h1>'
         f'<p>{esc(subtitle)}</p>{pill_html}</div>')


def stock_badge(stock):
    if stock == 0:
        return badge("Sold out", "dk-low")
    if stock < 10:
        return badge(f"Only {stock} left", "dk-few")
    return badge("In stock", "dk-ok")


def progress_steps(status, needs_approval):
    """Draft -> (Owner approval) -> Placed, with the current step highlighted."""
    names = ["Draft", "Owner approval", "Placed"] if needs_approval else ["Draft", "Placed"]
    states = ["todo"] * len(names)
    if status == "draft":
        states[0] = "active"
    elif status == "pending_approval":
        states[0], states[1] = "done", "active"
    elif status == "confirmed":
        states = ["done"] * len(names)
    elif status == "rejected":
        states[0], states[1] = "done", "failed"
        names[1] = "Not approved"
    elif status == "cancelled":
        states[0], names[0] = "failed", "Cancelled"
    marks = {"done": "✓", "failed": "✕"}
    steps = "".join(
        f'<div class="dk-step {state}"><div class="dot">{marks.get(state, i + 1)}</div>{esc(name)}</div>'
        for i, (name, state) in enumerate(zip(names, states))
    )
    return f'<div class="dk-steps">{steps}</div>'


def receipt(shop_name, order, footer):
    """A paper-style receipt built from database values. Text is escaped."""
    lines = "".join(
        f"<div class='line'><div>{item['quantity']} × {esc(item['name'])}"
        f"<div class='sub'>{esc(item['unit'])} @ {money(item['unit_price'])}</div></div>"
        f"<div class='r'>{money(item['line_total'])}</div></div>"
        for item in order["items"]
    )
    return (
        f"<div class='dk-receipt'><div class='shop'>{esc(shop_name)}</div>"
        f"<div class='meta'>Order #{order['order_id']} · {esc(order['created_at'][:16])} UTC</div>"
        f"<div class='rule'></div>{lines}<div class='rule'></div>"
        f"<div class='total'><span>Total</span><span class='amount'>{money(order['total'])}</span></div>"
        f"<div class='rule'></div><div class='thanks'>{esc(footer)}</div></div>"
    )


def table(headers, rows, right_align=()):
    """An HTML table. `rows` hold ready-made HTML cells: escape any text before passing it."""
    head = "".join(f'<th class="{"r" if i in right_align else ""}">{esc(h)}</th>'
                   for i, h in enumerate(headers))
    body = "".join(
        "<tr>" + "".join(f'<td class="{"r" if i in right_align else ""}">{cell}</td>'
                         for i, cell in enumerate(row)) + "</tr>"
        for row in rows
    )
    return f'<table class="dk-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def stock_bar(stock, scale):
    """A small coloured bar: red when low, orange when getting low, green otherwise."""
    width = 0 if scale <= 0 else min(100, round(stock * 100 / scale))
    colour = "#dc2626" if stock < 10 else "#f59e0b" if stock < 25 else "#16a34a"
    return f'<div class="dk-bar"><span style="width:{width}%;background:{colour}"></span></div>'


def watermark(author, year):
    """A faint, repeating diagonal "© year author" over the whole page.

    It sits on top of everything (so it shows in screenshots and recordings) but ignores the
    mouse and keyboard (pointer-events: none), so it never blocks a click or typing.
    The text is escaped twice: HTML-escaped for the SVG, then URL-encoded for the CSS url().
    """
    text = esc(f"© {year} {author}")
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' width='300' height='190'>"
        "<text x='50%' y='50%' text-anchor='middle' dominant-baseline='middle' "
        "transform='rotate(-28 150 95)' font-family='sans-serif' font-size='15' font-weight='700' "
        f"fill='rgb(22,36,27)' fill-opacity='0.07'>{text}</text></svg>"
    )
    image = f'url("data:image/svg+xml;utf8,{quote(svg)}")'   # quote() leaves no " to break out
    return (f"<style>.dk-watermark {{ background-image: {image}; }}</style>"
            '<div class="dk-watermark" aria-hidden="true"></div>')


def footer(author, year):
    return (f'<div class="dk-footer">© {year} {esc(author)} · All rights reserved · '
            f'Designed and built by {esc(author)}</div>')
