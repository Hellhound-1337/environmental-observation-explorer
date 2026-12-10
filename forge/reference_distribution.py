"""Within-station comparison to a bounded historical window, not climatic normals."""
from collections import Counter,defaultdict
from datetime import timedelta
from decimal import Decimal

import station_data as d

MIN_COUNT = 5
SUMMARY = "Descriptive selected-window distribution, not a climate anomaly, forecast, warning, or significance test."
RULE = ("Match the same weekday occurrence in each window and use only pairs where both observations are numeric. "
        "Require five or more valid pairs and at least 70% support among scheduled pairs. "
        "Trace, withheld and missing are not zeros. Weekday matching is a support rule, not a seasonality or climate adjustment.")


def quantile(values,fraction):
    idx=fraction*(len(values)-1)
    j=int(idx)
    return values[j] if idx==j else values[j]+(idx-j)*(values[j+1]-values[j])


def weekdays(a,b):
    return Counter((a+timedelta(days=i)).weekday() for i in range((b-a).days+1))


def slots(rows):
    by_occurrence=defaultdict(int)
    matched={}
    for row in sorted(rows,key=lambda x:x["date"]):
        day=d.iso(row["date"]).weekday()
        by_occurrence[day]+=1
        matched[day,by_occurrence[day]]=row
    return matched


def held_window_span(first,last):
    """Fit thresholds on reference values only, then score a separate observed window."""
    old=sorted(Decimal(row["value"]) for row in first if row["value"] is not None)
    new=[(row["date"],Decimal(row["value"])) for row in last if row["value"] is not None]
    output={"fit_numeric":len(old),"fit_days":len(first),"score_numeric":len(new),"score_days":len(last),
            "thresholds":None,"scored":[],"state":"insufficient_numeric_coverage"}
    if (len(old)<10 or len(old)*10<len(first)*7 or len(new)<5 or len(new)*10<len(last)*7):
        return output
    lo,hi=(quantile(old,Decimal(x)) for x in ("0.10","0.90"))
    scored=[dict(date=day,span_position=("below" if value<lo else "above" if value>hi else "within"),
                 minmax_position=("below" if value<old[0] else "above" if value>old[-1] else "within"))
            for day,value in new]
    return {**output,"state":"descriptive_holdout","thresholds":dict(p10=str(lo),p90=str(hi),
            min=str(old[0]),max=str(old[-1])),"scored":scored,
            "outside_p10_p90":sum(row["span_position"]!="within" for row in scored),
            "outside_minmax":sum(row["minmax_position"]!="within" for row in scored)}


def summarize(first,last):
    n,m=len(first),len(last)
    old,new=slots(first),slots(last)
    if set(old)!=set(new):
        raise ValueError("Reference and target must have the same scheduled weekday support.")
    pairs=[(before,new[k]) for k,before in old.items()]
    kept=[(before,after) for before,after in pairs if before["value"] is not None and after["value"] is not None]
    r=sorted(Decimal(before["value"]) for before,_ in kept)
    t=sorted(Decimal(after["value"]) for _,after in kept)
    paired_dates={after["date"] for _,after in kept}
    pairing=[dict(reference_date=before["date"],target_date=after["date"],
                  reference_status=before["status"],target_status=after["status"],included=after["date"] in paired_dates)
             for before,after in pairs]
    out={"reference_days":n,"reference_numeric":sum(v["value"] is not None for v in first),
         "target_days":m,"target_numeric":sum(v["value"] is not None for v in last),
         "paired_numeric_days":len(kept),"scheduled_pairs":len(pairs),"matching_slots":pairing,
         "reference_status_counts":dict(Counter(v["status"] for v in first)),
         "target_status_counts":dict(Counter(v["status"] for v in last)),
         "distribution":None,"target_daily_ranks":[],"held_window_span":held_window_span(first,last)}
    if len(kept)<MIN_COUNT or len(kept)*10<len(pairs)*7:
        return {**out,"state":"insufficient_numeric_coverage"}
    q25,mid,q75=[quantile(r,Decimal(q)) for q in ("0.25","0.50","0.75")]
    target=quantile(t,Decimal("0.50"))
    lo,hi=(quantile(r,Decimal(x)) for x in ("0.10","0.90"))
    ranks=[]
    for row in last:
        if row["date"] not in paired_dates:
            ranks.append({"date":row["date"],"status":row["status"],"value":row["value"],"paired_numeric":False,"below":None,"equal":None,"span_position":None})
        else:
            v=Decimal(row["value"])
            ranks.append({"date":row["date"],"status":row["status"],"value":row["value"],"paired_numeric":True,
                          "below":sum(x<v for x in r),"equal":sum(x==v for x in r),
                          "span_position":"below" if v<lo else "above" if v>hi else "within"})
    return {**out,"state":"descriptive","distribution":{"reference_q25":str(q25),"reference_median":str(mid),
            "reference_q75":str(q75),"target_median":str(target),"median_difference":str(target-mid),
            "reference_p10":str(lo),"reference_p90":str(hi),"below_p10":sum(x<lo for x in t),"above_p90":sum(x>hi for x in t)},
            "target_daily_ranks":ranks}


def apply(snapshot,current,ref):
    if type(ref) is not dict or set(ref)!={"start","end"}:
        raise ValueError("Choose a dated historical reference window.")
    a,b=d.date_range(ref["start"],ref["end"])
    c,e=d.date_range(current["start"],current["end"])
    if b>=c:
        raise ValueError("Historical reference must end before the target starts; do not reuse any dates.")
    if weekdays(a,b)!=weekdays(c,e):
        raise ValueError("Reference and target must contain the same weekday counts.")
    names=current["station_points"]
    old=d.compare(snapshot,[x["id"] for x in names],ref["start"],ref["end"],current["layer"])
    rows=[]
    for s in names:
        select=lambda x:[r for r in x["rows"] if r["station_id"]==s["id"]]
        rows.append({"station_id":s["id"],"station_name":s["name"],**summarize(select(old),select(current))})
    return {"schema":"s03-historical-window-distribution-v2","reference_start":ref["start"],"reference_end":ref["end"],
            "target_start":current["start"],"target_end":current["end"],"layer":current["layer"],"unit":current["unit"],
            "source":current["source"],"by_station":rows,"scope":SUMMARY,"coverage_rule":RULE,
            "holdout_rule":"Fit P10/P90 and reference min/max from reference values only; fit requires ≥10 numeric and 70% support. Separate target requires ≥5 numeric and 70% support. Ties stay inside. Report empirical crossings, not verified false positives or climate normals.",
            "method":"Linear interpolation between ordered supported-pair reference values at (n−1)p; exact tied counts, not continuous probabilities. The P10–P90 span uses the same estimator; explicitly retain ties inside the span. Reference selection is descriptive, not a validated warning calibration."}
