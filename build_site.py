"""Build the published site: every term's data file, terms.json, and index.html with the default term built in.

    python build_site.py OUT PREV    PREV = the previously published site (may be empty)
    python build_site.py --test      self-test, no network

The newest two terms UoS has published are fetched live. Older terms are saved copies from data/ or PREV.
A term that can't be fetched keeps its last good copy.
"""
import json
import shutil
import sys
from pathlib import Path

from uos_classes import Banner, clean, embed, grab

HERE = Path(__file__).resolve().parent


def read(path):
    """A usable data file, or None (missing, broken, empty, or for another term)."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if d["sections"] and path.name == f"uos-classes-{d['term']}.json" else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def build(out, prev, data=HERE / "data", banner=Banner, grab=grab):
    out, prev = Path(out), Path(prev)
    saved = {}  # code -> (data, path): the newer of data/ and the previously published copy
    for folder in (data, prev):
        for p in folder.glob("uos-classes-*.json"):
            d = read(p)
            if d and (d["term"] not in saved or (d.get("fetchedAt") or "") > (saved[d["term"]][0].get("fetchedAt") or "")):
                saved[d["term"]] = d, p
    try:
        was_live = {t["code"] for t in json.loads((prev / "terms.json").read_text(encoding="utf-8"))["terms"] if t["live"]}
    except (OSError, ValueError, KeyError, TypeError):
        was_live = set()

    fresh, live = {}, []
    try:
        b = banner()
        listing = sorted(b.terms(), key=lambda t: t["code"], reverse=True)
    except Exception as e:  # UoS down: publish the saved copies unchanged
        print(f"Could not list terms: {e}")
        listing, live = [], sorted(was_live)
    for t in listing[:8]:  # the newest few include any not yet published
        if len(live) == 2:
            break
        code = t["code"]
        try:
            d = grab(b, code, clean(t["description"]), [], "search") if b.subjects(code) else None
            ok = bool(d and d["sections"])
            failed = False
        except Exception as e:
            print(f"{code}: {e}")
            ok, failed = False, True
        if ok:
            fresh[code] = d
        elif not (code in was_live or failed and code in saved):
            continue
        live.append(code)

    out.mkdir(parents=True, exist_ok=True)
    index = []
    for code in sorted(set(saved) | set(fresh), reverse=True):
        path = out / f"uos-classes-{code}.json"
        if code in fresh:
            d = fresh[code]
            path.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        else:
            d, src = saved[code]
            shutil.copyfile(src, path)
        index.append({"code": code, "desc": d.get("termDesc") or code, "sections": len(d["sections"]),
                      "fetchedAt": d.get("fetchedAt"), "file": path.name, "live": code in live})
    if not index:
        print("No term data at all, nothing to publish.")
        return 1
    default = next((t["code"] for t in index if t["code"].endswith(("10", "20"))), index[0]["code"])
    page = embed((out / f"uos-classes-{default}.json").read_text(encoding="utf-8"))
    if page is None:
        print("uos-class-planner.html has no data marker.")
        return 1
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / ".nojekyll").touch()
    for p in HERE.glob("uos-prereqs-*.json"):
        shutil.copy(p, out)
    # written last: a folder with terms.json is a complete build
    (out / "terms.json").write_text(json.dumps({"default": default, "terms": index}, ensure_ascii=False), encoding="utf-8")
    for t in index:
        print(f"{t['code']} {t['desc']}: {t['sections']} sections, {'live' if t['live'] else 'saved'}"
              + (" (default)" if t["code"] == default else ""))
    return 0


def test():
    import tempfile

    def term(code, at, n=1):
        return {"v": 1, "term": code, "termDesc": code, "fetchedAt": at, "sections": [{"crn": at}] * n}

    def fake(published, broken=(), empty=(), down=False):
        class B:
            def terms(self):
                if down:
                    raise RuntimeError("down")
                return [{"code": c, "description": c + " (View Only)"} for c in {"202710", *published}]

            def subjects(self, code):
                return [1] if code in published else []

        def g(b, code, desc, courses, mode):
            assert code in published
            if code in broken:
                raise RuntimeError("HTTP 500")
            return term(code, "new", 0 if code in empty else 2)
        return {"banner": B, "grab": g}

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        data = tmp / "data"
        data.mkdir()
        for c in ("202610", "202615"):
            (data / f"uos-classes-{c}.json").write_text(json.dumps(term(c, "2026-10")), encoding="utf-8")

        def run(prev, name, **kw):
            assert build(tmp / name, tmp / prev, data=data, **kw) == 0
            j = json.loads((tmp / name / "terms.json").read_text(encoding="utf-8"))
            assert all(read(tmp / name / t["file"]) for t in j["terms"])
            assert f'"term":"{j["default"]}"' in (tmp / name / "index.html").read_text(encoding="utf-8").replace(": ", ":")
            return j["default"], {t["code"]: (t["live"], t["fetchedAt"]) for t in j["terms"]}

        everything = ("202620", "202615", "202610")
        first = run("none", "a", **fake(everything))
        assert first == ("202620", {"202620": (True, "new"), "202615": (True, "new"), "202610": (False, "2026-10")})
        for name, kw in (("down", {"down": True}), ("fail", {"broken": everything}), ("empty", {"empty": everything[:2]})):
            assert run("a", name, **{**fake(everything), **fake(everything, **kw)}) == first, name
        # a new semester appears by itself; spring leaves the live pair and keeps its published copy
        default, terms = run("a", "b", **fake(("202710", "202630", *everything)))
        assert default == "202710" and terms["202630"][0] and terms["202620"] == (False, "new")
        # a broken or empty previous file is ignored, and data/ still covers the term
        (tmp / "a" / "uos-classes-202615.json").write_text("", encoding="utf-8")
        assert run("a", "c", **fake(everything, down=True))[1]["202615"][1] == "2026-10"
        assert build(tmp / "d", tmp / "none", data=tmp / "none", **fake((), down=True)) == 1
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        test()
    else:
        sys.exit(build(*sys.argv[1:3]))
