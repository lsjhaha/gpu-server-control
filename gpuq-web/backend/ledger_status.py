"""Public experiment status, derived without mutating imported evidence."""
import re


def execution_state(stored, message):
    if stored == "snapshot_pending":
        return "awaiting_run"
    if stored == "snapshot_observed" and re.match(r"^\s*(?:N/A|不适用)(?:$|[\s(:：（])", message or "", re.I):
        return "not_applicable"
    return stored.removeprefix("snapshot_")


def evaluation_audit(plan, stages):
    snapshot = plan.get("snapshot") or {}
    lineage = snapshot.get("lineage")
    owner = snapshot.get("owner") or ("外部调度器" if snapshot else "GPUQ")
    items = []
    if lineage:
        tasks = plan["matrix"][lineage["task_axis"]]
        policy = snapshot.get("evaluation_policy", {})
        rule = policy.get("checkpoints", "latest_saved")
        tasks = policy.get("tasks", tasks)
        for key, setting in lineage["settings"].items():
            for folder in dict.fromkeys([*setting.get("configs", {}), *setting.get("saved", {})]):
                saved = setting.get("saved", {}).get(folder, [])
                target = (setting.get("configs", {}).get(folder) or {}).get("values", {}).get("updates")
                evidence = ("已保存 step "+str(max(saved))) if saved else "暂无已保存 checkpoint"
                if type(target) is int:
                    evidence += " / 目标 "+str(target)
                steps = (sorted(set(saved)) if rule == "all_saved" else
                         [max(saved)] if rule == "latest_saved" and saved else
                         [] if rule == "latest_saved" else rule)
                if not steps and not saved:
                    steps = [None]
                for task in tasks:
                    observations = setting.get("observations", {}).get(task, [])
                    for step in steps:
                        found = any(o.get("step")==step and o.get("config")==folder and o.get("score") is not None for o in observations)
                        items.append(dict(training=evidence,setting=setting["label"], config=folder, task=task, step=step,
                                          status="scored" if found else "missing_score" if step in saved else "missing_checkpoint",
                                          owner=owner))
        return dict(basis="declared" if policy else "latest_saved_comparison", items=items)
    if not snapshot:
        states = {(s["variant"], s["name"]):s["state"] for s in stages}
        for s in stages:
            spec = plan.get("stages", {}).get(s["name"], {})
            if not spec.get("needs"):
                continue
            ready = all(states.get((s["variant"], n))=="completed" for n in spec["needs"])
            items.append(dict(setting=s["identity"]["setting"], task=s["name"], stage_id=s["id"], job_id=s["job_id"],
                              training="、".join(n+" · "+states.get((s["variant"],n),"unknown") for n in spec["needs"]), inputs=s["input_refs"], status="ready_manual" if ready and s["state"]=="manual"
                              else "waiting_input" if s["state"]=="manual" else "completed_no_score" if s["state"]=="completed" and not s["results"].get("metrics") else s["state"], owner=owner))
    elif snapshot.get("receipts"):
        for s in stages:
            receipt=s.get("receipt",{})
            items.append(dict(setting=s["identity"]["setting"],task=s["name"],status=s["execution_state"],
                              owner=owner,job_id=receipt.get("job_id")))
        return dict(basis="external_execution",items=items)
    return dict(basis="workflow" if not snapshot else "external", items=items)
