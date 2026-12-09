from app import journal, releases
from app.errors import BusinessError, Conflict, Missing
from app.jsoncodec import digest, dump, integer, load, text

# 合并曝光超过均值该倍数的问题记为热门，其余记为冷门。
HOT_MULTIPLE = 2

METHOD = {
    "dedup": "同一查看者在同一问题同一代次下的重复查看只计一次曝光，选中去重后只计一次",
    "tiers": f"两代次合计查看人数超过均值 {HOT_MULTIPLE} 倍的问题为热门，其余为冷门",
    "exposure_weighted": "按曝光合计：全体去重选中者 ÷ 全体去重查看者，反映真实客流影响",
    "equal_weighted": "按问题等权：逐问题选中率的算术平均，冷门问题的改进不被热门淹没",
    "attribution": "曝光与选中按记录时的发布代次归属，新发布不改写历史样本",
}


def _blank():
    return {"viewers": 0, "views": 0, "selectors": 0, "selections": 0}


def _collect(db, base, candidate):
    # 按 (代次, 问题, 查看者) 去重聚合；流式游标，内存只随问题数增长。
    sides = {base: {}, candidate: {}}
    rows = db.execute(
        "SELECT i.generation AS generation, i.question AS question, i.actor AS actor, "
        "COUNT(DISTINCT i.id) AS views, COUNT(r.item) AS selections, "
        "MAX(r.item IS NOT NULL) AS chose "
        "FROM impressions i LEFT JOIN responses r ON r.impression = i.id AND r.event = 'selected' "
        "WHERE i.generation IN (?, ?) GROUP BY i.generation, i.question, i.actor",
        (base, candidate))
    for row in rows:
        stats = sides[row["generation"]].setdefault(row["question"], _blank())
        stats["viewers"] += 1
        stats["views"] += row["views"]
        stats["selections"] += row["selections"]
        stats["selectors"] += row["chose"]
    return sides


def _rate(part, whole):
    return round(part / whole, 6) if whole else None


def _side(stats):
    return {**stats, "rate": _rate(stats["selectors"], stats["viewers"])}


def _delta_pp(old, new):
    return round((new - old) * 100, 2) if old is not None and new is not None else None


def _weighted(rows, side):
    selectors = sum(row[side]["selectors"] for row in rows)
    viewers = sum(row[side]["viewers"] for row in rows)
    return {"viewers": viewers, "selectors": selectors, "rate": _rate(selectors, viewers)}


def _equal(rows, side):
    rates = [row[side]["rate"] for row in rows]
    return round(sum(rates) / len(rates), 6) if rates else None


def _tier_block(rows, side_a, side_b):
    base, candidate = _weighted(rows, side_a), _weighted(rows, side_b)
    return {"questions": len(rows), "base": base, "candidate": candidate,
            "delta_pp": _delta_pp(base["rate"], candidate["rate"])}


def compare(db, base_generation, candidate_generation):
    if base_generation == candidate_generation:
        raise BusinessError("Choose two distinct generations")
    releases.get_release(db, base_generation)
    releases.get_release(db, candidate_generation)
    sides = _collect(db, base_generation, candidate_generation)
    questions = sorted(set(sides[base_generation]) | set(sides[candidate_generation]))
    paired, unpaired = [], {"base_only": [], "candidate_only": []}
    for question in questions:
        base = sides[base_generation].get(question, _blank())
        candidate = sides[candidate_generation].get(question, _blank())
        if not base["viewers"] or not candidate["viewers"]:
            side = "base_only" if base["viewers"] else "candidate_only"
            unpaired[side].append({"question": question, **_side(base if base["viewers"] else candidate)})
            continue
        paired.append({"question": question, "viewers_total": base["viewers"] + candidate["viewers"],
                       "base": _side(base), "candidate": _side(candidate),
                       "delta_pp": _delta_pp(_rate(base["selectors"], base["viewers"]),
                                             _rate(candidate["selectors"], candidate["viewers"]))})
    mean_viewers = (sum(row["viewers_total"] for row in paired) / len(paired)) if paired else 0
    for row in paired:
        row["tier"] = "hot" if row["viewers_total"] > HOT_MULTIPLE * mean_viewers else "cold"
    paired.sort(key=lambda row: (-row["viewers_total"], row["question"]))
    hot = [row for row in paired if row["tier"] == "hot"]
    cold = [row for row in paired if row["tier"] == "cold"]
    weighted = {"base": _weighted(paired, "base"), "candidate": _weighted(paired, "candidate")}
    weighted["delta_pp"] = _delta_pp(weighted["base"]["rate"], weighted["candidate"]["rate"])
    equal = {"base_rate": _equal(paired, "base"), "candidate_rate": _equal(paired, "candidate")}
    equal["delta_pp"] = _delta_pp(equal["base_rate"], equal["candidate_rate"])
    verdict, reasons = _judge(paired, weighted, equal)
    return {"base_generation": base_generation, "candidate_generation": candidate_generation,
            "compared_questions": len(paired), "questions": [_public_row(row) for row in paired],
            "unpaired": unpaired, "exposure_weighted": weighted, "equal_weighted": equal,
            "tiers": {"hot": _tier_block(hot, "base", "candidate"),
                      "cold": _tier_block(cold, "base", "candidate")},
            "method": METHOD, "verdict": verdict, "verdict_reasons": reasons}


def _public_row(row):
    return {"question": row["question"], "tier": row["tier"],
            "base": row["base"], "candidate": row["candidate"], "delta_pp": row["delta_pp"]}


def _judge(paired, weighted, equal):
    if not paired:
        return "insufficient_data", ["两个代次没有共同覆盖的问题，无法对照"]
    reasons = [
        f"按曝光合计 {weighted['base']['rate']} → {weighted['candidate']['rate']}"
        f"（{weighted['delta_pp']} 个百分点），反映真实客流影响",
        f"按问题等权 {equal['base_rate']} → {equal['candidate_rate']}"
        f"（{equal['delta_pp']} 个百分点），反映逐问题平均表现",
    ]
    if weighted["delta_pp"] < 0:
        reasons.append("曝光合计下降意味着真实客流受损，冷门问题的等权改进不足以抵消")
        return "hold", reasons
    if equal["delta_pp"] < 0:
        reasons.append("客流合计未受损，但多数问题等权变差，建议补充数据后复核")
        return "watch", reasons
    reasons.append("两种口径均未下降，可以上线")
    return "ship", reasons


def submit(db, actor, payload):
    batch = text(payload.get("batch"), "batch", 96)
    base = integer(payload.get("base_generation"), "base_generation", 1)
    candidate = integer(payload.get("candidate_generation"), "candidate_generation", 1)
    identity = digest(["review", batch, base, candidate])
    saved = db.execute("SELECT fingerprint,response FROM reviews WHERE batch=?", (batch,)).fetchone()
    if saved is not None:
        if saved["fingerprint"] != identity:
            raise Conflict("Batch was already reviewed with different content")
        return load(saved["response"])
    result = {"batch": batch, **compare(db, base, candidate)}
    db.execute(
        "INSERT INTO reviews(batch,fingerprint,base_generation,candidate_generation,verdict,response,actor) "
        "VALUES (?,?,?,?,?,?,?)",
        (batch, identity, base, candidate, result["verdict"], dump(result), actor))
    journal.append(db, actor, "review", candidate,
                   {"batch": batch, "base_generation": base, "verdict": result["verdict"],
                    "compared_questions": result["compared_questions"],
                    "exposure_weighted_delta_pp": result["exposure_weighted"]["delta_pp"],
                    "equal_weighted_delta_pp": result["equal_weighted"]["delta_pp"]})
    return result


def stored(db, batch):
    row = db.execute("SELECT response FROM reviews WHERE batch=?",
                     (text(batch, "batch", 96),)).fetchone()
    if row is None:
        raise Missing("No review stored for batch")
    return load(row["response"])
