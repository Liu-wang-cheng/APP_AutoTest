# -*- coding: utf-8 -*-
"""解析机器人文件读取应答(`/System/FileStrOp`)。

`UploadStream.read_file()` 与 `CppAposSdkReadFile` 返回的都是信封:

    {"/System/FileStrOp": {"FilePath": "...", "FileData": "<文件正文>"}}

调用方要的是 `FileData` 正文; 文件不存在时一般是 `"{}"`。厂商不同机型
也可能直接返回纯文本, 这里一并兼容。

2026-12-04: 充电桩禁区/低电阈值读配置时直接 json.loads 信封, 参数永远
读不到 —— 统一走本模块。
"""
import json
import re


def unwrap_file_data(text):
    """从文件读取应答里取 FileData; 读不到返回空串。

    · 正常信封: {"/System/FileStrOp":{"FileData":"..."}} -> FileData
    · 纯文本: 原样返回(兼容把 FileData 直接返回的机型)
    · "{}"/空: 返回 ""
    · 非法 JSON 但含 "FileData":"...": 用正则抠出来(文件正文里有未转义
      换行时整段不是合法 JSON)
    """
    text = (text or "").strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
    except Exception:
        m = re.search(r'"FileData"\s*:\s*"([^"]*)"', text, re.S)
        if m:
            return m.group(1).replace("\\n", "\n").strip()
        return "" if text.startswith("{") else text
    if not isinstance(data, dict):
        return ""
    op = data.get("/System/FileStrOp")
    if isinstance(op, str):
        try:
            op = json.loads(op)
        except Exception:
            op = {}
    if isinstance(op, dict):
        value = op.get("FileData")
    else:
        value = data.get("FileData")
    return str(value or "").strip()
