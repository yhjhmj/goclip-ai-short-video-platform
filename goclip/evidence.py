"""Bind each claim to a server-selected, unmerged timeline entry."""

import re


def originals(groups, vid=None):
    for group in groups:
        for s in group["segments"]:
            if s["video_id"] != group["video_id"] or (vid and s["video_id"] != vid):
                continue
            yield {**s, "text": s["text"][:1800]}


def check(claims, evidence):
    checked = []
    for claim in claims[:8] if isinstance(claims, list) else []:
        if not isinstance(claim, dict) or set(claim) != {"text", "id", "quote"}:
            continue
        if not all(isinstance(v, str) and v.strip() for v in claim.values()):
            continue
        ref = claim["id"]
        source = evidence.get(ref)
        quote, text = claim["quote"].strip(), claim["text"].strip()
        if not source or quote not in source["text"] or len(text) > 500:
            continue
        # Only the renderer can add citation numbers or playback timestamps.
        if re.search(r"[\[【]\s*\d+|\d{1,2}[:：]\d{2}\b|[\r\n]", text):
            continue
        checked.append({"text": text, "id": ref, "quote": quote})
    return checked


def render(found, valid, covered):
    refs = list(dict.fromkeys(c["id"] for c in valid)) or list(found)[:6]
    claims = [{**c, "citation": refs.index(c["id"]) + 1} for c in valid]
    status = (
        "verified"
        if covered
        else "partial"
        if valid
        else "excerpts"
        if refs
        else "empty"
    )
    info = {
        "sources": [found[k] for k in refs],
        "verified": covered,
        "verification": status,
        "claims": claims,
    }
    lines = [f"{c['text']} [{c['citation']}]" for c in claims]
    if status == "partial":
        lines.append("证据不足，未能完整回答。")
    elif status == "excerpts":
        lines.append("未获得可核验的结论，以下仅为原文：")
        lines.extend(f"[{i}] {found[k]['text'][:160]}" for i, k in enumerate(refs, 1))
    elif status == "empty":
        lines.append("没有找到相关语音或画面文字。请换个关键词或扩大检索范围。")
    return info, lines if valid else ["\n".join(lines)]
