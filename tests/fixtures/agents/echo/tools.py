def gather(task, context):
    if context.get("fail"):
        raise RuntimeError("boom")
    return {"note": context.get("note", "not yok")}


def actions(model_text, sources, context):
    out = []
    for line in model_text.splitlines():
        if line.startswith("ACTION:"):
            out.append({"action": line.split(":", 1)[1].strip(),
                        "payload": {"line": line, "sources": sources, "context_keys": sorted(context)}})
    return out
