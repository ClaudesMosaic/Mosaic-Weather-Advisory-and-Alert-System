"""
Mosaic Weather Advisory and Alert System: email builder

Reads output/results.json and config/network.yaml and writes:
  output/email.html   the email body (open it in a browser to preview)
  output/email.json   subject + body together, for Power Automate to send

Two layouts:
  Flag days   bottom line, weather events, affected truck runs, then the full
              forecast tables
  Calm days   a short version: bottom line, a few lines of forecast, outlook

Built with tables and inline styles, since that's what Outlook renders reliably.

Run it with:  python src/build_email.py
"""

import base64
import json
import os
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

import yaml

import summary

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "network.yaml"
RESULTS_PATH = ROOT / "output" / "results.json"
HTML_PATH = ROOT / "output" / "email.html"
JSON_PATH = ROOT / "output" / "email.json"

# Mosaic brand palette
ALABASTER, FLAX, CLAY, WALNUT, MOSS = "#F2EEEA", "#D5CEC3", "#A89D8F", "#6A5641", "#395125"
GREEN = MOSS                 # good news: eased, cleared, all clear
INK = "#2B2621"              # body text, a warm near-black
MUTED = WALNUT               # secondary text (Clay is too light for small text)
LINE = FLAX
ZEBRA = "#F8F6F3"
FLAG_BG, FLAG_BAR, FLAG_TXT = "#fbe5e1", "#c23b2a", "#9b2c1e"
WATCH_BG, WATCH_BAR = "#fbf3cf", "#c9a400"
MINOR_BG, MINOR_BAR = "#fdebd9", "#e07a1f"
CLEAR_BG = "#E6EBDF"
# Severity badges: (fill, text, label, border). Light fills with dark text read clearly in every mail app.
SEV_BADGE = {"significant": ("#c23b2a", "#ffffff", "Significant"),
             "minor": ("#fcd9b6", "#7a3500", "Minor"),
             None: ("#fbefb4", "#5c4a00", "Heads-up")}
SEV_BORDER = {"#c23b2a": "#c23b2a", "#fcd9b6": "#e07a1f", "#fbefb4": "#c9a400", "#E6EBDF": "#8A9A78"}
CHANGE_BADGE = {"new": (WALNUT, "NEW"), "worse": ("#c23b2a", "WORSE"), "better": (MOSS, "BETTER")}
OUTLOOK = {"a": ("#fcd9b6", "Potential hazard"), "y": ("#fbefb4", "Worth watching"), "g": ("#E6EBDF", "Nothing notable")}
STATE_NAMES = {"VA": "Virginia", "MD": "Maryland", "NC": "North Carolina", "DC": "Washington, DC", "DE": "Delaware", "WV": "West Virginia"}
# Brand fonts: IvyPresto Display for headings, DM Sans for everything else. Mail apps that can't
# load them (desktop Outlook, mostly) fall back to Georgia and Arial, which keep the same feel.
FONT = "font-family:'DM Sans',Arial,Helvetica,sans-serif;"
HEAD_FONT = "font-family:'IvyPresto Display','ivypresto-display',Georgia,'Times New Roman',serif;"
H2 = f"{HEAD_FONT}font-size:21px;font-weight:normal;color:{MOSS};line-height:1.2;"
TABLE = "role=\"presentation\" width=\"100%\" cellpadding=\"0\" cellspacing=\"0\" style=\"border-collapse:collapse;table-layout:fixed\""


def e(s):
    return escape(str(s)) if s is not None else ""


def temp(v):
    return "–" if v is None else f"{v}°"


def clock_str(hm):
    t = datetime.strptime(hm, "%H:%M")
    return t.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def day_part(dt):
    """'Mon night', 'Tue AM', 'Tue PM'. Just after midnight still counts as the night before."""
    if dt.hour < 4:
        return f"{(dt - timedelta(hours=5)).strftime('%a')} night"
    return f"{dt.strftime('%a')} {'AM' if dt.hour < 12 else 'PM' if dt.hour < 18 else 'night'}"


def short_when(start_iso, end_iso):
    """'Mon night to Tue AM', for subject lines."""
    a = day_part(datetime.fromisoformat(start_iso))
    b = day_part(datetime.fromisoformat(end_iso) - timedelta(minutes=1))
    return a if a == b else f"{a} to {b}"


def badge(bg, fg, text):
    """Inline badge (NEW / WORSE / BETTER)."""
    return (f"<span style=\"display:inline-block;background:{bg};color:{fg};border:1px solid {bg};{FONT}font-size:11px;font-weight:bold;"
            f"padding:2px 7px;white-space:nowrap\">{e(text)}</span>")


def sev_badge(bg, fg, text):
    """Severity badge in its own cell. A table keeps the padding in desktop Outlook."""
    bd = SEV_BORDER.get(bg, bg)
    return (f"<table role=\"presentation\" cellpadding=\"0\" cellspacing=\"0\" style=\"border-collapse:collapse\"><tr>"
            f"<td style=\"background:{bg};border:1px solid {bd};padding:3px 9px;{FONT}font-size:12px;font-weight:bold;color:{fg};white-space:nowrap\">"
            f"{e(text)}</td></tr></table>")


def change_badge(c):
    """NEW / WORSE / BETTER, placed in front of the item's name."""
    if c not in CHANGE_BADGE:
        return ""
    bg, text = CHANGE_BADGE[c]
    return badge(bg, "#ffffff", text) + " "


def notes_line(notes):
    if not notes:
        return ""
    eased = all(" no longer " in n or " down to " in n for n in notes)
    return f"<br><span style=\"font-size:13px;color:{GREEN if eased else FLAG_TXT}\">{e('; '.join(notes))}.</span>"


# ----------------------------------------------------------------------
# Sections
# ----------------------------------------------------------------------
LOGO_PATH = ROOT / "assets" / "mosaic-wordmark-email.png"


def wordmark_html():
    """The MOSAIC wordmark as an image made from the official logo file, built into the email.
    If a mail app won't show it, the styled alt text reads MOSAIC in Moss instead."""
    try:
        b64 = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
    except OSError:
        return f"<div style=\"{HEAD_FONT}font-size:40px;line-height:1;letter-spacing:3px;color:{MOSS}\">MOSAIC</div>"
    return (f"<img src=\"data:image/png;base64,{b64}\" width=\"250\" height=\"56\" alt=\"MOSAIC\" "
            f"style=\"display:block;border:0;width:250px;height:auto;{HEAD_FONT}font-size:38px;letter-spacing:3px;color:{MOSS}\">")


def header_band(heading, gen):
    """Mosaic wordmark and tagline on Alabaster, then the report name. Live text, so it shows
    even when a mail app blocks images."""
    return (f"<table role=\"presentation\" width=\"100%\" cellpadding=\"0\" cellspacing=\"0\" style=\"border-collapse:collapse;background:{ALABASTER}\">"
            f"<tr><td style=\"padding:20px 22px 0 22px\">"
            f"{wordmark_html()}"
            f"<div style=\"{FONT}font-size:12.5px;letter-spacing:1.6px;color:{WALNUT};margin-top:7px\">ONE PARTNER. EVERY DETAIL.</div>"
            f"</td></tr>"
            f"<tr><td style=\"padding:14px 22px 16px 22px\">"
            f"<div style=\"height:2px;line-height:2px;font-size:0;background:{MOSS};margin-bottom:12px\">&nbsp;</div>"
            f"<div style=\"{HEAD_FONT}font-size:24px;line-height:1.15;color:{WALNUT}\">Weather System</div>"
            f"<div style=\"{FONT}font-size:13px;color:{WALNUT};margin-top:4px\">{heading} for {gen.strftime('%A, %b ')}{gen.day}. "
            f"The weather map is attached.</div></td></tr></table>")


def bottom_line_box(r, worst):
    bar, bg = {"flag": (FLAG_BAR, FLAG_BG), "minor": (MINOR_BAR, MINOR_BG),
               "watch": (WATCH_BAR, WATCH_BG)}.get(worst, (GREEN, CLEAR_BG))
    icon = {"flag": "&#9888;&#65039;", "minor": "&#9888;&#65039;", "watch": "&#128993;"}.get(worst, "&#9989;")
    note = (f"<div style=\"{FONT}font-size:11px;color:{MUTED};margin-top:6px\">Summary written by Claude from the forecast data below.</div>"
            if r.get("bottom_line_by_ai") else "")
    body = "".join(f"<div style=\"{FONT}font-size:16px;line-height:1.45;color:{INK};margin-top:4px\">{e(x)}</div>"
                   for x in summary.lines(r["bottom_line"]))
    return (f"<table {TABLE}><tr><td width=\"5\" style=\"background:{bar}\"></td>"
            f"<td style=\"background:{bg};padding:12px 14px\">"
            f"<div style=\"{FONT}font-size:12px;font-weight:bold;letter-spacing:.06em;color:{MUTED};text-transform:uppercase\">{icon} The bottom line</div>"
            f"{body}{note}</td></tr></table>")


def events_table(events):
    if not events:
        return ""
    td = f"style=\"{FONT}font-size:14px;color:{INK};padding:8px 8px 8px 0;border-bottom:1px solid {LINE};vertical-align:top\""
    rows = []
    for ev in events:
        bg, fg, word = SEV_BADGE[ev["severity"] if ev["level"] == "flag" else None]
        where = ev["regions"] if ev["regions"] in ("the whole network", "most of the network") else ev["regions"]
        alerts = f" {', '.join(ev['alerts'])} in effect." if ev.get("alerts") else ""
        rows.append(
            f"<tr><td width=\"100\" {td}>{sev_badge(bg, fg, word)}</td>"
            f"<td {td}>{change_badge(ev.get('change'))}<b>{e(ev['title'])}: {e(where)}</b><br>"
            f"<span style=\"font-size:13px;color:{MUTED}\">{e(summary.where_text(ev))}{e(ev['detail'])}{e(alerts)}</span>{notes_line(ev.get('notes'))}</td>"
            f"<td width=\"160\" {td}>{e(ev['when'])}</td></tr>")
    return (f"<div style=\"{H2}margin:20px 0 6px\">Weather events, next 3 days</div>"
            f"<table {TABLE}><colgroup><col width=\"100\"><col><col width=\"160\"></colgroup>{''.join(rows)}</table>")


def runs_section(r):
    """Truck runs, at the bottom of the email. NEW / WORSE / BETTER badges show what changed."""
    gone = [c for c in r.get("cleared", []) if not c["regions"]]
    if not r["run_events"] and not gone:
        return ""
    gone_html = (f"<div style=\"{FONT}font-size:13px;color:{GREEN};margin-top:8px\"><b>No longer flagged since the last report:</b> "
                 f"<span style=\"color:{INK}\">{e('; '.join(c['title'] + ', ' + c['when'].split(',')[0] for c in gone))}</span></div>") if gone else ""
    return (f"<div style=\"{H2}margin:26px 0 4px;padding-top:12px;border-top:2px solid {MOSS}\">Truck runs</div>"
            + runs_table(r["run_events"]) + gone_html
            + ("" if r["run_events"] else f"<div style=\"{FONT}font-size:14px;color:{MUTED}\">No truck runs flagged now.</div>"))


def also_changed(r):
    """Location changes that no badge, note or 'no longer expected' line shows (mostly official alerts)."""
    rest = [c for c in r.get("changes") or [] if c.get("scope") != "run" and c["kind"] == "alert"]
    if not rest:
        return ""
    return (f"<div style=\"{FONT}font-size:13px;color:{INK};margin-top:10px\"><b>Also changed:</b> "
            f"{e('; '.join(c['phrase'] + ', ' + c['when'] for c in rest))}.</div>")


def runs_table(run_events):
    if not run_events:
        return ""
    td = f"style=\"{FONT}font-size:14px;color:{INK};padding:8px 8px 8px 0;border-bottom:1px solid {LINE};vertical-align:top\""
    rows = []
    for r in run_events:
        bg, fg, word = SEV_BADGE[r["severity"] if r["level"] == "flag" else None]
        rows.append(
            f"<tr><td width=\"100\" {td}>{sev_badge(bg, fg, word)}</td>"
            f"<td {td}>{change_badge(r.get('change'))}<b>{e(r['label'].split(',')[0])} {e(r['name'])}</b>"
            f" <span style=\"color:{MUTED}\">leaves {e(clock_str(r['depart']))}</span><br>"
            f"<span style=\"font-size:13px;color:{MUTED}\">{e(r['where'])}, about {e(r['from'])} to {e(r['to'])}: {e(', '.join(r['why']))}.</span></td></tr>")
    return f"<div style=\"height:6px;line-height:6px;font-size:0\">&nbsp;</div><table {TABLE}><colgroup><col width=\"100\"><col></colgroup>{''.join(rows)}</table>"


CHANGE_ICON = {"runs": "&#9650;", "new": "&#9650;", "worse": "&#9650;", "amount": "&#9650;", "timing": "&#9201;&#65039;", "alert": "&#9888;&#65039;",
               "better": "&#9660;", "dropped": "&#10003;"}


def since_label(r):
    if not r.get("compared_to"):
        return "the last email"
    t = datetime.fromisoformat(r["compared_to"])
    when = t.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    gen = datetime.fromisoformat(r["generated"])
    day = "" if t.date() == gen.date() else f" {t.strftime('%a')}"
    return f"the{day} {when} email"


def change_subject(r, tag):
    ch = r["changes"]
    top = ch[0]
    up = any(c["rank"] >= 2 for c in ch)
    icon = "⚠️" if up else "✅"
    s = f"{icon} {tag}: {top['phrase']}"
    if len(ch) > 1:
        s += f" + {len(ch) - 1} more"
    return s


def change_rows(ch):
    rows = []
    for c in ch:
        up = c["rank"] >= 2
        color = FLAG_BAR if up else GREEN
        icon = CHANGE_ICON.get(c["kind"], "&#8226;")
        if c["kind"] == "amount":
            icon = "&#9650;" if " up to " in c["phrase"] else "&#9660;"
        if c["kind"] == "alert" and " ended" in c["phrase"]:
            icon, color = "&#10003;", GREEN
        if c["kind"] == "timing" and "no longer" in c["phrase"]:
            color = GREEN
        rows.append(
            f"<tr><td width=\"26\" style=\"{FONT}font-size:14px;color:{color};padding:5px 0;vertical-align:top\">{icon}</td>"
            f"<td style=\"{FONT}font-size:14px;color:{INK};padding:5px 0;vertical-align:top\"><b>{e(c['phrase'])}</b>"
            f"<span style=\"color:{MUTED}\"> &nbsp;{e(c['when'])}</span></td></tr>")
    return f"<table {TABLE}><colgroup><col width=\"26\"><col></colgroup>{''.join(rows)}</table>"


def loc_changes(r):
    return [c for c in r.get("changes") or [] if c.get("scope") != "run"]


def changes_box(r):
    """Location changes at the top. Truck run changes go in the truck runs section."""
    ch = loc_changes(r)
    if not ch:
        return ""
    n = len(ch)
    # Flags that didn't change, so nothing drops out of view (this box replaces the bottom line)
    said = " | ".join(c["phrase"] for c in ch)
    still = [summary.event_sentence(x) for x in r["events"]
             if x["level"] == "flag" and x.get("change") is None and not (x["title"] in said and x["regions"] in said)]
    still_html = (f"<div style=\"{FONT}font-size:14px;color:{INK};margin-top:8px;padding-top:8px;border-top:1px solid {LINE}\">"
                  f"<b>Still in effect:</b> {e(' '.join(still))}</div>") if still else ""
    return (f"<table {TABLE}><tr><td style=\"border:2px solid {MOSS};padding:10px 14px\">"
            f"<div style=\"{H2}margin-bottom:4px\">"
            f"What changed since {e(since_label(r))} ({n} change{'s' if n != 1 else ''})</div>"
            f"{change_rows(ch)}{still_html}</td></tr></table>"
            f"<div style=\"height:12px;line-height:12px;font-size:0\">&nbsp;</div>")


def cleared_line(cleared):
    if not cleared:
        return ""
    items = "; ".join(f"{c['title']}{' for ' + c['regions'] if c['regions'] else ''}, {c['when']}" for c in cleared)
    return (f"<div style=\"{FONT}font-size:13px;color:{GREEN};margin-top:10px\"><b>No longer expected since the last report:</b> "
            f"<span style=\"color:{INK}\">{e(items)}</span></div>")


def forecast_tables(day, cfg):
    by_state = {}
    for key, loc in cfg["locations"].items():
        by_state.setdefault(loc["state"], []).append(key)
    th = f"style=\"{FONT}font-size:13px;font-weight:bold;color:#ffffff;background:{GREEN};padding:6px 8px;text-align:left\""
    thr = th.replace("text-align:left", "text-align:right")
    out = []
    for state, keys in by_state.items():
        rows = []
        for i, k in enumerate(keys):
            v = day["locations"].get(k)
            if not v:
                continue
            s = v["summary"]
            minor = v["status"] == "flag" and v.get("sev") == "minor"
            bg = MINOR_BG if minor else FLAG_BG if v["status"] == "flag" else WATCH_BG if v["status"] == "watch" else (ZEBRA if i % 2 else "#ffffff")
            mark = "&#9888;&#65039; " if v["status"] == "flag" else ""
            td = f"style=\"{FONT}font-size:14px;color:{INK};padding:6px 8px;border-bottom:1px solid {LINE};background:{bg}\""
            tdr = td.replace("padding:6px 8px", "padding:6px 8px;text-align:right")
            rows.append(
                f"<tr><td width=\"170\" {td}>{mark}<b>{e(v['name'])}</b></td><td width=\"165\" {td}>{e(s['conditions'])}</td>"
                f"<td width=\"115\" {tdr}>{temp(s['high'])} / {temp(s['low'])}</td><td width=\"75\" {tdr}>{s['pop']}%</td>"
                f"<td width=\"75\" {tdr}>{s['rain_in']:.2f}\"</td><td width=\"80\" {tdr}>{s['snow_in']:.1f}\"</td></tr>")
        out.append(
            f"<div style=\"{HEAD_FONT}font-size:17px;color:{WALNUT};margin:16px 0 6px\">{e(STATE_NAMES.get(state, state))}</div>"
            f"<table role=\"presentation\" width=\"680\" cellpadding=\"0\" cellspacing=\"0\" style=\"border-collapse:collapse;table-layout:fixed;width:100%;max-width:680px\">"
            f"<colgroup><col width=\"170\"><col width=\"165\"><col width=\"115\"><col width=\"75\"><col width=\"75\"><col width=\"80\"></colgroup>"
            f"<tr><th width=\"170\" {th}>Location</th><th width=\"165\" {th}>Conditions</th><th width=\"115\" {thr}>High / Low</th>"
            f"<th width=\"75\" {thr}>Precip</th><th width=\"75\" {thr}>Rain</th><th width=\"80\" {thr}>Snow</th></tr>"
            f"{''.join(rows)}</table>")
    return "".join(out)


def day_line(day):
    locs = list(day["locations"].values())
    highs = [v["summary"]["high"] for v in locs if v["summary"]["high"] is not None]
    lows = [v["summary"]["low"] for v in locs if v["summary"]["low"] is not None]
    conds = {}
    for v in locs:
        conds.setdefault(v["summary"]["conditions"], []).append(v["name"])
    if len(conds) == 1:
        c = f"{next(iter(conds))} across the network."
    else:
        main = max(conds, key=lambda c: len(conds[c]))
        others = "; ".join(f"{c.lower()} at {', '.join(n)}" for c, n in conds.items() if c != main)
        c = f"Mostly {main.lower()}; {others}."
    temps = f" Highs {min(highs)}° to {max(highs)}°, lows {min(lows)}° to {max(lows)}°." if highs and lows else ""
    return c + temps


def days_list(r, first, outlook_days, title):
    """One row per date: days within 3 days use the flags, days 4 to 7 the early outlook."""
    td = f"style=\"{FONT}font-size:14px;color:{INK};padding:7px 8px 7px 0;border-bottom:1px solid {LINE};vertical-align:top\""
    rows = []
    for i, day in enumerate(r["flag_days"]):
        if i < first:
            continue
        evs = [x for x in r["events"] if i in x.get("days", [])]
        flagged = [x for x in evs if x["level"] == "flag"]
        if flagged:
            sev = "significant" if any(x["severity"] == "significant" for x in flagged) else "minor"
            color, fg, word = SEV_BADGE[sev]
        elif evs:
            color, fg, word = SEV_BADGE[None]
        else:
            color, fg, word = OUTLOOK["g"][0], INK, "Nothing notable"
        names = "; ".join(f"{x['title']}, {x['regions']}" for x in (flagged or evs)[:3])
        text = (names + ". " if names else "") + day_line(day)
        rows.append(
            f"<tr><td width=\"110\" {td}><b>{e(day['label'])}</b></td>"
            f"<td width=\"135\" {td}>{sev_badge(color, fg, word)}</td>"
            f"<td {td}>{e(text)}</td></tr>")
    for o in outlook_days:
        color, word = OUTLOOK[o["level"]]
        if o["locations"] and all(v.get("no_data") for v in o["locations"].values()):
            color, word = "#e1e6df", "Not available yet"
        rows.append(
            f"<tr><td width=\"110\" {td}><b>{e(o['label'])}</b><br><span style=\"font-size:12px;color:{MUTED}\">{e(o['confidence'])} confidence</span></td>"
            f"<td width=\"135\" {td}>{sev_badge(color, INK, word)}</td>"
            f"<td {td}>{e(o['summary'])}</td></tr>")
    if not rows:
        return ""
    return (f"<div style=\"{H2}margin:22px 0 2px\">{e(title)}</div>"
            f"<div style=\"{FONT}font-size:12px;color:{MUTED};margin-bottom:6px\">Flags cover the next 3 days. Days 4 to 7 are early signals only.</div>"
            f"<table {TABLE}><colgroup><col width=\"110\"><col width=\"135\"><col></colgroup>{''.join(rows)}</table>")


def outlook(outlook_days):
    if not outlook_days:
        return ""
    if all(o["level"] == "g" for o in outlook_days) and not any(
            o["locations"] and all(v.get("no_data") for v in o["locations"].values()) for o in outlook_days):
        highs = [v["high"] for o in outlook_days for v in o["locations"].values() if v.get("high") is not None]
        rng = f" Highs {min(highs)}° to {max(highs)}°." if highs else ""
        return (f"<div style=\"{H2}margin:20px 0 6px\">What's coming, days 4 to 7</div>"
                f"<div style=\"{FONT}font-size:14px;line-height:1.6;color:{INK}\"><b>{e(outlook_days[0]['label'])} to {e(outlook_days[-1]['label'])}:</b> "
                f"nothing notable.{rng} <span style=\"color:{MUTED}\">(Early signals only.)</span></div>")
    rows = []
    for o in outlook_days:
        color, word = OUTLOOK[o["level"]]
        if o["locations"] and all(v.get("no_data") for v in o["locations"].values()):
            color, word = "#e1e6df", "Not available yet"
        td = f"style=\"{FONT}font-size:14px;color:{INK};padding:7px 8px 7px 0;border-bottom:1px solid {LINE};vertical-align:top\""
        rows.append(
            f"<tr><td width=\"110\" {td}><b>{e(o['label'])}</b><br><span style=\"font-size:12px;color:{MUTED}\">{e(o['confidence'])} confidence</span></td>"
            f"<td width=\"135\" {td}><span style=\"display:inline-block;background:{color};padding:2px 8px;font-size:12px;font-weight:bold;white-space:nowrap\">{word}</span></td>"
            f"<td {td}>{e(o['summary'])}</td></tr>")
    return (f"<div style=\"{H2}margin:22px 0 2px\">What's coming, days 4 to 7</div>"
            f"<div style=\"{FONT}font-size:12px;color:{MUTED};margin-bottom:6px\">Early signals only. Flags and truck checks start once a day is within 3 days.</div>"
            f"<table {TABLE}><colgroup><col width=\"110\"><col width=\"135\"><col></colgroup>{''.join(rows)}</table>")


def how_to_read():
    return (f"<div style=\"{FONT}font-size:12px;line-height:1.5;color:{MUTED};margin-top:18px;border-top:1px solid {LINE};padding-top:10px\">"
            f"<b style=\"color:{INK}\">How to read this:</b> "
            f"<b>Significant</b> means heavy snow (3 inches or more in 12 hours), a tenth of an inch or more of ice, or an official winter storm or ice storm warning. "
            f"<b>Minor</b> means it meets a flag (any ice or sleet, rush-hour snow, an advisory) but at lower amounts. "
            f"<b>Heads-up</b> means close to a flag, or a risk like refreeze or gusty wind. "
            f"<b>NEW</b>, <b>WORSE</b> and <b>BETTER</b> compare with the last report sent. "
            f"Truck runs are checked for the hours each truck is expected on each stretch. "
            f"Open the attached map for routes, times and traffic cameras.</div>")


# ----------------------------------------------------------------------
# Subject line
# ----------------------------------------------------------------------
def subject_for(r, tag):
    flags = [x for x in r["events"] if x["level"] == "flag"]
    runs = [x for x in r["run_events"] if x["level"] == "flag"]
    watches = [x for x in r["events"] if x["level"] != "flag"] + [x for x in r["run_events"] if x["level"] != "flag"]
    changed = "update" not in tag and any(x.get("change") in ("new", "worse") for x in flags + runs)
    if flags:
        top = flags[0]
        s = f"⚠️ {tag}: {top['title']}, {top['regions']}, {short_when(top['start'], top['end'])}"
        more = len(flags) - 1
        if more:
            s += f" + {more} more"
        if changed:
            s += " (updated)"
        return s
    if runs:
        top = runs[0]
        return f"⚠️ {tag}: {top['name']} run flagged, {top['label'].split(',')[0]}" + (" (updated)" if changed else "")
    if watches:
        w = watches[0]
        what = f"{w['title']}, {w['regions']}" if "title" in w else f"{w['name']} run"
        return f"🟡 {tag}: no flags, heads-up: {what}"
    return f"✅ {tag}: all clear for the next 3 days"


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------
def main():
    cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    r = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    flag_days, outlook_days = r["flag_days"], r["outlook_days"]
    gen = datetime.fromisoformat(r["generated"])

    # RUN_MODE is set by the workflow: morning, check or manual. RUN_SLOT is the check's time, like "3 PM".
    mode = os.environ.get("RUN_MODE", "morning")
    slot = os.environ.get("RUN_SLOT", "")
    tag = {"morning": "MWS 6 AM", "check": f"MWS {slot} update".replace("  ", " "), "manual": "MWS update"}.get(mode, "MWS")
    heading = {"morning": "6 AM network forecast", "check": f"{slot} update, sent because the forecast changed,".strip(),
               "manual": "On-demand update"}.get(mode, "Network forecast")

    flags = [x for x in r["events"] if x["level"] == "flag"]
    run_flags = [x for x in r["run_events"] if x["level"] == "flag"]
    worst = "flag" if flags or run_flags else "watch" if r["events"] or r["run_events"] else "clear"
    box = ("flag" if any(x["severity"] == "significant" for x in flags)
           else "minor" if flags else "watch" if r["events"] else "clear")
    summary.mark_severity(r)
    if mode == "check" and r.get("changes"):
        subject = change_subject(r, tag)
    else:
        subject = subject_for(r, tag)
        if any(o["level"] == "a" for o in outlook_days):
            subject += " (watch later this week)"

    notes = []
    if r.get("missing"):
        notes.append(f"No forecast available for: {', '.join(r['missing'])}.")
    if "open_meteo" in r.get("sources_used", []):
        notes.append("Some locations used the backup forecast source because the Weather Service was unavailable.")
    note_html = "".join(f"<div style=\"{FONT}font-size:13px;color:{FLAG_TXT};margin:0 0 8px\">{e(n)}</div>" for n in notes)

    if worst == "flag":
        body_main = (events_table(r["events"]) + also_changed(r) + cleared_line([c for c in r.get("cleared", []) if c["regions"]])
                     + f"<div style=\"{H2}margin:22px 0 0\">Today, {e(flag_days[0]['label'])}</div>"
                     + forecast_tables(flag_days[0], cfg)
                     + days_list(r, 1, outlook_days, "Coming days"))
    else:
        # Calm-day short version: heads-ups (if any) and a few lines of forecast
        body_main = (events_table(r["events"]) + also_changed(r) + cleared_line([c for c in r.get("cleared", []) if c["regions"]])
                     + days_list(r, 0, outlook_days, "Day by day"))

    body = f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(subject)}</title>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;600;700&display=swap" rel="stylesheet"></head>
<body style="margin:0;padding:0;background:{ALABASTER}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{ALABASTER}"><tr><td align="center" style="padding:16px 10px">
<table role="presentation" width="680" cellpadding="0" cellspacing="0" style="max-width:680px;width:100%;background:#ffffff;border:1px solid {FLAX}"><tr><td>
{header_band(heading, gen)}
</td></tr><tr><td style="padding:16px 20px 20px 20px">
{note_html}
{bottom_line_box(r, box)}
{body_main}
{runs_section(r)}
{how_to_read()}
<div style="{FONT}font-size:12px;color:{WALNUT};margin-top:10px">
Sources: National Weather Service, with Open-Meteo as backup. Generated {gen.strftime('%I:%M %p').lstrip('0')}.
Reporting only, not a go or no-go call.</div>
</td></tr></table>
</td></tr></table>
</body></html>"""

    HTML_PATH.write_text(body, encoding="utf-8")
    JSON_PATH.write_text(json.dumps({"subject": subject, "html": body}, ensure_ascii=False), encoding="utf-8")
    print(f"Subject: {subject}")
    print(f"Saved {HTML_PATH.relative_to(ROOT)} and {JSON_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
