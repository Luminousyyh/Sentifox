"""Rebuild the real-data atlas from SNAP's four sx-askubuntu archives.

Usage: python tools/askubuntu.py /directory/with/archives
No raw IDs, timestamps or post text are included in the site files.
"""

from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "site"
FILES = {
    "": "54af4be03bf77030e8894e445679c4e20614f0b82d68fc8cb49431f70e07a0f6",
    "-a2q": "46c2f034aa4fb8d89e69e5cb33ae9f422bdf6a42bb7b76c4ed20538bea496b83",
    "-c2q": "638b48214e7792cceae5d614935264490c57281c4c91beea8515e41859a62a8a",
    "-c2a": "97eec2ef371b1b88ae430bfb33500c3c6588cfa0ecc49483a4e2f464249018bf",
}


def rows(folder, suffix):
    path = folder / f"sx-askubuntu{suffix}.txt.gz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != FILES[suffix]:
        raise ValueError(f"Archive checksum mismatch: {path.name}")
    with gzip.open(path) as f:
        for line in f:
            a, b, time = map(int, line.split())
            yield a, b, time


def month(t):
    d = datetime.fromtimestamp(t, timezone.utc)
    return (d.year - 2009) * 12 + d.month - 1


def sample(edges, positions):
    # Rank by distinct peers. Assign a peer to its strongest selected hub for
    # layout only. Keep every observed direction between the selected hubs and peers.
    contacts = defaultdict(Counter)
    for (a, b), w in edges.items():
        if a != b:
            contacts[a][b] += w
            contacts[b][a] += w
    roots = sorted(contacts, key=lambda a: (-len(contacts[a]), positions[a]))[:6]
    chosen = dict.fromkeys(roots)
    for a in roots:
        peers = sorted(contacts[a], key=lambda b: (-contacts[a][b], positions[b]))
        for b in peers[:36]:
            if b not in chosen:
                chosen[b] = a
    dots = []
    for b in chosen:
        hub = b if b in roots else max(roots, key=lambda a: contacts[b][a])
        dots.append([positions[b], roots.index(hub), len(contacts[b])])
    local = {a: i for i, a in enumerate(chosen)}
    links = []
    for a in roots:
        for b in contacts[a]:
            if b in local and (b not in roots or local[b] > local[a]):
                links.append([local[a], local[b], edges[a, b], edges[b, a]])
    return dict(hubs=len(roots), nodes=dots, links=links)


def build(folder):
    # Multiset equality preserves repeated interactions in the same second.
    ledger = Counter(rows(folder, ""))
    counts = [[0, 0, 0] for _ in range(87)]
    for k, suffix in enumerate(("-a2q", "-c2q", "-c2a")):
        for a, b, t in rows(folder, suffix):
            ledger[a, b, t] -= 1
            counts[month(t)][k] += 1
    if any(ledger.values()):
        raise ValueError("Union of typed events differs from the published file")
    del ledger
    first, pairs = {}, set()
    months = [Counter() for _ in counts]
    for a, b, t in rows(folder, ""):
        i = month(t)
        for v in (a, b):
            first[v] = min(i, first.get(v, i))
        pairs.add((a, b))
        months[i][a, b] += 1
    if (len(first), len(pairs)) != (159316, 596933):
        raise ValueError("Node or ordered pair count disagrees with SNAP")
    # Positions are fixed across months. No source identifier or lookup table is exported.
    order = sorted(first, key=lambda v: (first[v], hashlib.sha256(f"ask-{v}".encode()).digest()))
    pos = {v: idx for idx, v in enumerate(order)}
    seen, output, activity = 0, [], []
    for i, edges in enumerate(months):
        total = sum(edges.values())
        if total != sum(counts[i]):
            raise ValueError("Monthly count mismatch")
        active = {a for e in edges for a in e}
        new = sum(first[a] == i for a in active)
        seen += new
        bits = bytearray((seen + 7) // 8)
        for a in active:
            j = pos[a]
            bits[j // 8] |= 1 << (j % 8)
        activity.append(base64.b64encode(bits).decode())
        same = sum(w for (a, b), w in edges.items() if a == b)
        output.append(dict(month=f"{2009+i//12}-{i%12+1:02d}", active=len(active), new=new,
                           seen=seen, total=total, cross=total-same, same=same, answers=counts[i][0],
                           question_comments=counts[i][1], answer_comments=counts[i][2],
                           graph=sample(edges, pos)))
    if seen != 159316 or sum(r["total"] for r in output) != 964437:
        raise ValueError("Totals differ from the reference")
    return output, activity


def preview(rows):
    """An animated README thumbnail from monthly counts, without JavaScript."""
    peak = max(r["total"] for r in rows)
    bars = []
    for i, r in enumerate(rows):
        for col, key in (("#435554", "total"), ("#ff8c57", "cross")):
            h = 119 * r[key] / peak
            bars.append(f'<rect x="{410+i*6}" y="{181-h:.2f}" width="4" height="{h:.2f}" fill="{col}"/>')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 968 244" role="img">
<title>Ask Ubuntu interaction records per month, January 2009 through March 2016</title>
<style>
text{{font-family:Inter,Arial,sans-serif;fill:#fffdf8}}
.caption{{font:13px monospace;fill:#c5cfca}}
@media(prefers-reduced-motion:no-preference){{
#reveal{{animation:play 13s ease-in-out infinite}}
@keyframes play{{0%{{transform:scaleX(.25)}} 70%,100%{{transform:scaleX(1)}}}}
}}
</style>
<defs><clipPath id="clip"><rect id="reveal" x="0" width="522" height="195"/></clipPath></defs>
<rect width="968" height="244" rx="16" fill="#1e2322"/>
<text x="36" y="47" class="caption">SENTIFOX   /   ASK UBUNTU</text>
<text x="34" y="121" font-size="63" font-weight="bold" letter-spacing="-3">{sum(r['total'] for r in rows):,}</text>
<text x="38" y="156" font-size="19">interactions across {rows[-1]['seen']:,} accounts</text>
<text x="38" y="211" style="fill:#ff9563;font-size:16px">Explore the network  ↗</text>
<rect x="410" y="35" width="10" height="10" fill="#ff8c57"/>
<text x="428" y="45" class="caption">Cross-account</text>
<rect x="580" y="35" width="10" height="10" fill="#617976"/>
<text x="598" y="45" class="caption">Same account</text>
<path d="M410 181H932" stroke="#919e98"/>
<g transform="translate(410 0)" clip-path="url(#clip)"><g transform="translate(-410 0)">{''.join(bars)}</g></g>
<text x="410" y="211" class="caption">2009-01</text>
<text x="932" y="211" text-anchor="end" class="caption">2016-03</text>
</svg>
"""


def save(records, activity):
    (ROOT / "askubuntu-preview.svg").write_text(preview(records), encoding="utf8")
    with (ROOT / "askubuntu.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[k for k in records[0] if k != "graph"],
                                extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    for name, variable, value in (("atlas", "askUbuntu", records), ("presence", "monthlyPresence", activity)):
        data = json.dumps(value, separators=(",", ":"))
        (ROOT / (name + ".js")).write_text(
            "// Generated by tools/askubuntu.py from Stanford SNAP.\nconst " + variable +
            " = " + data + ";\n", encoding="utf8")
    print(len(records), "UTC months,", records[-1]["seen"], "accounts,",
          sum(r["cross"] for r in records), "cross-account records")


if __name__ == "__main__":
    save(*build(Path(sys.argv[1])))
