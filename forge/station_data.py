"""Offline observation contract and bounded official NOAA Daily Summaries adapter."""
import csv
from collections import Counter
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal
from hashlib import sha256
import io
from itertools import combinations
import json
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

HERE=Path(__file__).resolve().parent
MAX_BYTES=262_144
LAYERS={"PRCP":("Daily precipitation","mm"),"TMAX":("Daily maximum temperature","°C"),"TMIN":("Daily minimum temperature","°C")}
ATLANTIC=("USW00094728","USW00014739")
PACIFIC=("USW00024233","USW00023174")
STATIONS=ATLANTIC
NOAA_STATIONS=ATLANTIC+PACIFIC
BASE="https://www.ncei.noaa.gov/access/services/data/v1"
SCHEMA="s03-daily-station-v1"
DEFAULT_SHA="d9e36d07bb1b8d23ba319c8c023b21969d1d9beef3da4f22a2cf8ddb8643234d"
CSV_FIELDS=("station_id","name","latitude_deg","longitude_deg","date","layer","value","unit","status")
STATUS={"reported","measured_zero","trace","missing","withheld"}
REVIEWED_LINEAGE = {
    "1": "NWS CF6 daily climate summaries",
    "W": "NCEI Integrated Surface Data WBAN/ASOS daily summaries",
}


def iso(s):
    if not isinstance(s,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",s):
        raise ValueError("Use ISO date YYYY-MM-DD")
    return date.fromisoformat(s)


def date_range(start,end,max_days=90):
    a,b=iso(start),iso(end)
    if not 0<=(b-a).days<max_days:
        raise ValueError(f"Select a chronological date range of 1–{max_days} days")
    return a,b


def strict_object(items):
    out={}
    for k,v in items:
        if k in out:raise ValueError("Duplicate JSON field")
        out[k]=v
    return out


def bounded(raw):
    if not 0<len(raw)<=MAX_BYTES:raise ValueError("Input must be 1–262,144 bytes")
    return raw


def decimal_text(value,lo,hi):
    if not isinstance(value,str) or not re.fullmatch(r"-?[0-9]{1,5}(?:[.][0-9]{1,8})?",value):
        raise ValueError("Unsupported numeric value or coordinate")
    v=Decimal(value)
    if not lo<=v<=hi:raise ValueError("Value outside supported coordinate or physical range")
    return str(v)


def station(key,name,lat,lon):
    if not isinstance(key,str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,23}",key):
        raise ValueError("Unsupported station ID")
    if not isinstance(name,str) or not name.strip() or len(name)>110 or not name.isprintable():
        raise ValueError("Station name must be printable and at most 110 characters")
    if (lat=="")!=(lon==""):
        raise ValueError("Supply both latitude and longitude, or leave both blank")
    return dict(id=key,name=name,latitude_deg=(decimal_text(lat,-90,90) if lat else None),
                longitude_deg=(decimal_text(lon,-180,180) if lon else None))


def measure(layer,value,status):
    if layer not in LAYERS or status not in STATUS:raise ValueError("Unsupported layer or status")
    if status=="trace":
        if layer!="PRCP" or value not in ("","0","0.0","0.00"):
            raise ValueError("Trace is precipitation and has no numeric value")
        return None,"trace"
    if status in {"missing","withheld"}:
        if value!="":raise ValueError("A missing or withheld reading must be blank")
        return None,status
    v=decimal_text(value,0,1000) if layer=="PRCP" else decimal_text(value,-90,65)
    if status=="measured_zero" and Decimal(v)!=0:raise ValueError("Measured zero should have value zero")
    return v,"measured_zero" if Decimal(v)==0 else "reported"


def insert_station(stations,item):
    k=item["id"]
    if k in stations and stations[k]!=item:raise ValueError("Station name or location conflicts within snapshot")
    stations[k]=item
    if len(stations)>12:raise ValueError("At most 12 stations per import")


def dataset(stations,records,prov):
    if not records:raise ValueError("Snapshot has no observations")
    ds=sorted({v["date"] for v in records})
    return dict(schema=SCHEMA,stations=sorted(stations.values(),key=lambda k:k["id"]),records=records,provenance=prov,
                display_extent=dict(start=ds[0],end=ds[-1]))


def load_user_csv(raw):
    stream=io.StringIO(bounded(raw).decode("utf-8-sig"),newline="")
    reader=csv.reader(stream,strict=True)
    if tuple(next(reader,[]))!=CSV_FIELDS:raise ValueError("CSV header must match the workbench import template")
    stations,records,seen={},[],set()
    for row in reader:
        if len(row)!=len(CSV_FIELDS):raise ValueError("Unexpected CSV columns")
        key,name,lat,lon,day,layer,value,unit,status=row
        iso(day)
        s=station(key,name,lat,lon)
        insert_station(stations,s)
        idx=(key,day,layer)
        if idx in seen:raise ValueError("Duplicate station date and layer")
        seen.add(idx)
        if layer not in LAYERS or unit!=LAYERS[layer][1]:
            raise ValueError("Expected mm for PRCP; °C for TMAX and TMIN")
        value,status=measure(layer,value,status)
        records.append(dict(station_id=key,date=day,layer=layer,unit=unit,value=value,status=status,source_attributes=None))
        if len(records)>5000:raise ValueError("At most 5,000 imported readings")
    return dataset(stations,records,dict(provider="Operator-supplied local CSV",transport="import",raw_sha256=sha256(raw).hexdigest(),
               bytes=len(raw),retrieved_utc=None,source_publication_date=None,units="metric asserted by CSV schema",
               quality_note="Status provided by operator; original NOAA flags not available"))


def noaa_query(stations,start,end):
    if not isinstance(stations,list) or not 1<=len(stations)<=4 or not all(isinstance(x,str) and x in NOAA_STATIONS for x in stations) or len(set(stations))!=len(stations):
        raise ValueError("The NOAA endpoint supports only the four named station IDs in this release")
    a,b=date_range(start,end,max_days=31)
    if not date(1900,1,1)<=a<=b<datetime.now(timezone.utc).date():
        raise ValueError("Choose past station calendar days (1900 onward)")
    q=dict(dataset="daily-summaries",stations=",".join(stations),startDate=start,endDate=end,dataTypes="TMAX,TMIN,PRCP",
           units="metric",includeAttributes="true",includeStationName="true",includeStationLocation="true",format="json")
    return BASE+"?"+urllib.parse.urlencode(q)


def load_noaa(raw,receipt,transport):
    keys=set(LAYERS)|{k+"_ATTRIBUTES" for k in LAYERS}|{"STATION","NAME","DATE","LATITUDE","LONGITUDE","ELEVATION"}
    dates=date_range(receipt["start"],receipt["end"],31)
    allowed=receipt["stations"]
    if sha256(bounded(raw)).hexdigest()!=receipt["sha256"] or len(raw)!=receipt["bytes"]:
        raise ValueError("NOAA snapshot hash or byte count does not match")
    if noaa_query(allowed,receipt["start"],receipt["end"])!=receipt["url"]:
        raise ValueError("Unexpected NOAA snapshot endpoint or query")
    doc=json.loads(raw,object_pairs_hook=strict_object)
    if not isinstance(doc,list) or not 1<=len(doc)<=len(allowed)*31:
        raise ValueError("No usable daily records; previous snapshot retained")
    stations,records,seen={},[],set()
    for row in doc:
        if not isinstance(row,dict) or row.keys()-keys or row.get("STATION") not in allowed:
            raise ValueError("Source station or schema did not match the query")
        day=iso(row.get("DATE"))
        idx=(row["STATION"],day)
        if idx in seen or not dates[0]<=day<=dates[1]:raise ValueError("Unexpected or duplicate station date")
        seen.add(idx)
        s=station(row["STATION"],row.get("NAME"),row.get("LATITUDE",""),row.get("LONGITUDE",""))
        insert_station(stations,s)
        for k,(_,unit) in LAYERS.items():
            a,v=row.get(k+"_ATTRIBUTES"),row.get(k)
            if a is None and v is None:
                value,status=None,"missing"
            else:
                if not isinstance(a,str) or not isinstance(v,str) or not re.fullmatch(r"[A-Z0-9, ]{2,40}",a):
                    raise ValueError("NOAA observation missing required quality metadata")
                fields=a.split(",")
                if len(fields) not in {3,4}:raise ValueError("Unsupported NOAA attributes")
                mf,qf=fields[:2]
                if qf.strip() or (mf.strip() and not (k=="PRCP" and mf=="T")):value,status=None,"withheld"
                elif k=="PRCP" and mf=="T":value,status=measure(k,v,"trace")
                else:value,status=measure(k,v,"reported")
            records.append(dict(station_id=s["id"],date=day.isoformat(),layer=k,unit=unit,value=value,status=status,source_attributes=a))
    if set(stations)!=set(allowed):
        raise ValueError("At least one requested NOAA station is absent; last snapshot retained")
    code_counts=Counter(r["source_attributes"].split(",")[2].strip()
                        for r in records if r["source_attributes"] is not None)
    lineage=[dict(code=key,label=REVIEWED_LINEAGE.get(key,"No reviewed source label"),
                  count=code_counts[key]) for key in sorted(code_counts)]
    out=dataset(stations,records,dict(provider="NOAA / NCEI Daily Summaries", source_lineage=lineage,transport=transport,source_url=receipt["url"],
        source_publication_date=None,query_extent=dict(start=receipt["start"],end=receipt["end"]),requested_station_ids=allowed,
        raw_sha256=receipt["sha256"],bytes=len(raw),retrieved_utc=receipt["retrieved_utc"],units="metric requested",
        quality_note="Native NOAA attributes retained. Trace is nonnumeric; quality-flagged and unsupported measurement flags are withheld."))
    out["display_extent"]=out["provenance"]["query_extent"]
    return out


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None


def fetch_noaa_snapshot(stations,start,end,opener=None):
    url=noaa_query(stations,start,end)
    opener=opener or urllib.request.build_opener(NoRedirect)
    request=urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"S03/Forge station archive research"})
    try:
        with opener.open(request,timeout=8) as r:
            if r.status!=200 or r.headers.get_content_type()!="application/json":
                raise ValueError("NOAA did not return an accepted JSON response")
            raw=bounded(r.read(MAX_BYTES+1))
    except urllib.error.HTTPError as e:
        raise ValueError(f"NOAA HTTP {e.code}; no retries. The last verified snapshot was retained.") from None
    except (OSError,urllib.error.URLError):
        raise ValueError("NOAA refresh unavailable. The last verified snapshot was retained.") from None
    receipt=dict(url=url,sha256=sha256(raw).hexdigest(),bytes=len(raw),retrieved_utc=datetime.now(timezone.utc).isoformat(),
                 start=start,end=end,stations=stations)
    out=load_noaa(raw,receipt,"verified official fetch")
    return out,raw,receipt


def fetch_noaa(stations,start,end,opener=None):
    return fetch_noaa_snapshot(stations,start,end,opener)[0]


def offline_snapshot():
    raw=(HERE/"noaa-dual.json").read_bytes()
    receipt=json.loads((HERE/"noaa-dual-receipt.json").read_bytes(),object_pairs_hook=strict_object)
    if receipt["sha256"]!=DEFAULT_SHA:
        raise ValueError("Built-in snapshot differs from the sealed hash")
    return load_noaa(raw,receipt,"cached official archive"),raw,receipt


def offline():
    return offline_snapshot()[0]


def compare(snapshot,ids,start,end,layer):
    a,b=date_range(start,end)
    if not isinstance(ids,list) or not 1<=len(ids)<=4 or any(not isinstance(x,str) for x in ids) or len(set(ids))!=len(ids) or layer not in LAYERS:
        raise ValueError("Select 1–4 distinct available stations and a single metric layer")
    station_map={s["id"]:s for s in snapshot["stations"]}
    if any(x not in station_map for x in ids):raise ValueError("Station not in snapshot")
    e=snapshot["display_extent"]
    begin,finish=iso(e["start"]),iso(e["end"])
    exact={(v["station_id"],v["date"]):v for v in snapshot["records"] if v["layer"]==layer}
    unit=LAYERS[layer][1]
    result=[]
    comparisons={pair:[] for pair in combinations(ids,2)}
    summary={k:{state:0 for state in ("reported","measured_zero","trace","missing","withheld","outside_snapshot")} for k in ids}
    for i in range((b-a).days+1):
        dt=a+timedelta(days=i)
        day=dt.isoformat()
        same_day=[]
        for k in ids:
            v=exact.get((k,day)) or dict(station_id=k,date=day,layer=layer,unit=unit,value=None,
                         status="missing" if begin<=dt<=finish else "outside_snapshot",source_attributes=None)
            result.append(v);same_day.append(v)
            summary[k][v["status"]]+=1
        by_id=dict(zip(ids,same_day))
        for (j,k),series in comparisons.items():
            p,q=by_id[j]["value"],by_id[k]["value"]
            if p is not None and q is not None:
                series.append(Decimal(q)-Decimal(p))
    paired=comparisons.get(tuple(ids),[])
    pairs=[dict(first=j,second=k,n=len(series),
                mean_second_minus_first=str(sum(series)/len(series)) if series else None)
           for (j,k),series in comparisons.items()]
    days=(b-a).days+1
    in_bounds=max(0,(min(b,finish)-max(a,begin)).days+1)
    return dict(schema="s03-daily-comparison-v1",
      calendar_coverage=dict(snapshot_start=e["start"],snapshot_end=e["end"],
                             selected_days=days,in_snapshot_bounds_days=in_bounds,outside_snapshot_days=days-in_bounds),
      station_points=[station_map[x] for x in ids],start=start,end=end,layer=layer,
      unit=unit,rows=result,status_counts=summary,source=snapshot["provenance"],pairwise=pairs,
      paired=dict(n=len(paired),compared_days=days,mean_second_minus_first=str(sum(paired)/len(paired)) if paired else None,
                  rule="Two stations only; both numeric on the same station-date label. No interpolation or climate anomaly claim."))
