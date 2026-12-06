"""Looker Studio Linking API: a URL that creates the AI Munshi dashboard over the curated BigQuery views
(https://developers.google.com/looker-studio/integrate/linking-api). Opening it creates a report owned by the
person who clicks, with one data source per view; the views are de-identified (SDP tokens)."""

from urllib.parse import urlencode

VIEWS = [("v_daily_summary", "Daily summary"), ("v_vendor_scorecard", "Vendor scorecard"),
         ("v_stock_days_left", "Stock days left"), ("v_approval_history", "Approvals"),
         ("v_latency", "Voice latency"), ("v_cost_per_transaction", "Cost per transaction"),
         ("v_eval_accuracy", "Eval accuracy")]


def link(project: str, dataset: str) -> str:
    q = {"c.mode": "edit", "r.reportName": "AI Munshi · site operations"}
    for i, (view, name) in enumerate(VIEWS):
        q.update({f"ds.ds{i}.connector": "bigQuery", f"ds.ds{i}.type": "TABLE", f"ds.ds{i}.projectId": project,
                  f"ds.ds{i}.datasetId": dataset, f"ds.ds{i}.tableId": view,
                  f"ds.ds{i}.datasourceName": f"Munshi · {name}"})
    return "https://lookerstudio.google.com/reporting/create?" + urlencode(q)
