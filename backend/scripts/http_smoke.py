"""HTTP 冒烟脚本：起 uvicorn 后按真实请求验证保管交接与标本受理。

用法：
    WORKBENCH_DB=/tmp/workbench.sqlite3 .venv/bin/uvicorn app.main:app --port 8000
    .venv/bin/python scripts/http_smoke.py [http://127.0.0.1:8000]

脚本用「样本 A-19 从甲组移交到乙组」这条主线，依次验证：
登记受理、发起移交、非接收组签收被拒、接收组核查标本后签收、重复签收被拒、
旧组只读、旧组授权联被拒、新组用交接后的授权联受理、回执和台账可追溯。
"""
import json
import os
import sys
import urllib.parse
import urllib.request

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("SMOKE_BASE", "http://127.0.0.1:8000")
BASE = ROOT.rstrip("/") + "/api"


def call(method, path, body=None, group=None, operator=None):
    # 查询串里的中文要百分号编码，否则 http.client 直接拒绝发送。
    if "?" in path:
        head, query = path.split("?", 1)
        path = head + "?" + urllib.parse.quote(query, safe="=&")
    req = urllib.request.Request(
        BASE + path, method=method,
        data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    # http.client 只能写 Latin-1 头；中文组名按 UTF-8 写成 Latin-1 字节，
    # 服务端 request_identity 会还原（这条路径也一并验证）。
    if group:
        req.add_header("X-Workbench-Group", group.encode("utf-8").decode("latin-1"))
    if operator:
        req.add_header("X-Workbench-Operator", operator.encode("utf-8").decode("latin-1"))
    with urllib.request.urlopen(req) as response:
        return json.loads(response.read())


def main():
    print(call("POST", "/sample", {
        "values": {"样本编号": "A-19", "样本类型": "血清", "采集日期": "2026-05-01"},
        "保管组": "甲组", "经办人": "张工"})["message"])
    print("登记后:", call("GET", "/sample", group="甲组")["items"][-1])
    transaction = call("POST", "/sample/A-19/custody/transfers", {
        "接收组": "乙组", "保管组": "甲组", "经办人": "张工"})["entry"]
    print("发起移交:", transaction["id"], transaction["status"])
    print("非接收组签收:", call("POST", f"/sample/custody/{transaction['id']}/receive", {
        "保管组": "甲组", "经办人": "李工"})["message"])
    print("接收组签收:", call("POST", f"/sample/custody/{transaction['id']}/receive", {
        "保管组": "乙组", "经办人": "李工", "核查标本": True})["message"])
    print("重复签收:", call("POST", f"/sample/custody/{transaction['id']}/receive", {
        "保管组": "乙组", "经办人": "李工"})["message"])
    row = call("GET", "/sample", group="乙组")["items"][-1]
    print("乙组:", row["只读"], "有效保管组=", row["有效保管组"])
    old = call("GET", "/sample", group="甲组")["items"][-1]
    print("甲组:", old["只读"], "有效保管组=", old["有效保管组"])
    print("甲组迟到提交:", call("POST", "/specimen", {
        "values": {"标本编号": "SP-1", "来源样本": "A-19", "制作方法": "石蜡切片",
                   "保管授权联": "CUST-A-19"},
        "保管组": "甲组", "经办人": "张工"})["message"])
    print("乙组接续受理:", call("POST", "/specimen", {
        "values": {"标本编号": "SP-2", "来源样本": "A-19", "制作方法": "涂片",
                   "保管授权联": "CUST-A-19-2"},
        "保管组": "乙组", "经办人": "李工"})["message"])
    print("领用回执:", call("GET", "/specimen/receipts?样本编号=A-19", group="甲组")["items"])
    print("样本交接台账:", call(
        "GET", "/sample/custody?样本编号=A-19&history=true", group="甲组")["items"])


if __name__ == "__main__":
    main()
