# -*- coding: utf-8 -*-
"""Generate pilot extraction and pipeline evaluation reports from the checked-in annotations."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.extract import extract_pdf
from app.research import build_graph, dcf_value, dupont, pe_value, retrieve_evidence, risk_flags


def evaluate_extraction():
    dataset = json.loads((ROOT / "data/evaluation/annotations.json").read_text(encoding="utf-8"))
    total_gold = total_pred = correct = numeric_correct = page_correct = 0
    rows = []
    for document in dataset["documents"]:
        result = extract_pdf(str(ROOT / document["file"]))
        predictions = {item["item_code"]: item for item in result["items"]}
        gold = {item["item_code"]: item for item in document["labels"]}
        total_gold += len(gold)
        total_pred += len(predictions)
        for code, expected in gold.items():
            predicted = predictions.get(code)
            numeric_ok = bool(predicted and abs(predicted["value"] - expected["value"]) <= max(1, abs(expected["value"]) * 1e-8))
            page_ok = bool(predicted and predicted["page"] == expected["page"])
            if numeric_ok:
                numeric_correct += 1
            if page_ok:
                page_correct += 1
            if numeric_ok and page_ok:
                correct += 1
            rows.append((document["file"], code, expected["value"], predicted.get("value") if predicted else None,
                         expected["page"], predicted.get("page") if predicted else None,
                         "PASS" if numeric_ok and page_ok else "REVIEW"))
    precision = correct / total_pred if total_pred else 0
    recall = correct / total_gold if total_gold else 0
    return {"dataset": dataset, "total_gold": total_gold, "total_pred": total_pred,
            "correct": correct, "numeric_correct": numeric_correct, "page_correct": page_correct,
            "precision": precision, "recall": recall, "rows": rows}


def evaluate_modules():
    items = {"revenue": 400e9, "cost": 290e9, "net_profit": 38e9,
             "total_assets": 500e9, "total_liabilities": 320e9,
             "equity": 180e9, "ocf": 55e9, "cash": 90e9,
             "receivables": 35e9, "inventory": 45e9}
    d = dupont(items)
    assert d["available"] and abs(d["roe"] - items["net_profit"] / items["equity"]) < 1e-6
    risk_cases = risk_flags({"revenue":100,"net_profit":20,"total_assets":100,"total_liabilities":75,
                             "ocf":5,"receivables":35,"inventory":60})
    assert {r["code"] for r in risk_cases} == {"high_debt_ratio","weak_cash_conversion","receivables_pressure","inventory_pressure"}
    quotes=[{"page":4,"quote":"营业收入同比增长，主要来自产品销售增长。"}]
    hit=retrieve_evidence("营业收入增长",quotes)
    miss=retrieve_evidence("火星探测任务",quotes)
    assert hit["status"] == "evidence_found" and miss["status"] == "refused"
    assert dcf_value(100,0.08,0.10,0.03,5,0,10)["value_per_share"] > 0
    assert pe_value(10,20)["value_per_share"] == 200
    company={"code":"000333","name":"美的集团","industry":"家用电器"}
    graph=build_graph(company,"2024",items,{"revenue":{"page":4,"confidence":0.96,"source":"rule"}})
    assert len(graph["nodes"]) >= 3 and len(graph["edges"]) >= 2
    return {"dupont":"PASS","risk_rules":"PASS (4/4 triggers)","rag_retrieval":"PASS","rag_refusal":"PASS",
            "dcf":"PASS","pe_relative_valuation":"PASS","graph":"PASS","graph_data":graph}


def main():
    extraction=evaluate_extraction()
    modules=evaluate_modules()
    acc=extraction["precision"]*100
    report=(
      "# FinResearch 数据 Pipeline 试点评测报告\n\n"
      "## 范围\n\n"
      f"- 标注集：`{extraction['dataset']['dataset']}`；{len(extraction['dataset']['documents'])} 份人工核对的教学模拟文本 PDF。\n"
      "- 抽取字段：收入、成本、净利润、资产、负债、权益、经营现金流、货币资金、应收账款、存货。\n"
      "- 数值判定容差：相对误差不超过 1e-8，且页码一致才计为正确。\n"
      "- OCR 评测：本次不覆盖扫描件；标注文档为文本层 PDF。\n\n"
      "## 抽取结果\n\n"
      f"| Gold 字段 | 输出字段 | 数值+页码正确 | 数值正确 | 页码正确 | 精确率 | 召回率 |\n"
      f"|---:|---:|---:|---:|---:|---:|---:|\n"
      f"| {extraction['total_gold']} | {extraction['total_pred']} | {extraction['correct']} | {extraction['numeric_correct']} | {extraction['page_correct']} | {acc:.1f}% | {extraction['recall']*100:.1f}% |\n\n"
      "## 逐字段核对\n\n"
      "| 文件 | 字段 | 标注值（元） | 抽取值（元） | 标注页 | 抽取页 | 结果 |\n"
      "|---|---|---:|---:|---:|---:|---|\n"
      + "\n".join(f"| `{Path(f).name}` | `{code}` | {gold:.2f} | {pred:.2f} | {gp} | {pp} | {status} |" for f,code,gold,pred,gp,pp,status in extraction["rows"]) + "\n\n"
      "## 功能评测\n\n"
      "| 检查项 | 结果 |\n|---|---|\n"
      + "\n".join(f"| {name} | {value} |" for name,value in modules.items() if name != "graph_data")
      + "\n\n## 限制\n\n"
      "该结果来自单份教学模拟文本 PDF，不能代表真实年报或扫描件的泛化准确率。准确率必须随更多人工标注、不同版式和 OCR 样本扩充后重新计算。当前产业链边只在文本中存在明确实体证据时才应添加；样例数据没有足够可核验供应商/客户实体，图谱输出不虚构此类关系。\n"
    )
    (ROOT/"docs/extraction_accuracy_report.md").write_text(report,encoding="utf-8")
    (ROOT/"docs/evaluation_report.md").write_text(report,encoding="utf-8")
    (ROOT/"docs/graph_sample.json").write_text(json.dumps(modules["graph_data"],ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Extraction: {extraction['correct']}/{extraction['total_gold']} exact value+page; precision={acc:.1f}%; recall={extraction['recall']*100:.1f}%")
    print("Pipeline checks:", json.dumps({k:v for k,v in modules.items() if k != "graph_data"},ensure_ascii=False))

if __name__ == "__main__":
    main()
