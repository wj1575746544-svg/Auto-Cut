"""Shared structured model calls and the packaged factory writing standard."""

from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from . import workflow


FACTORY_PROFILE = "factory-b2b"
STRING = {"type": "string"}


def array(items):
    return {"type": "array", "items": items}


def record(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def choice(*values):
    return {"type": "string", "enum": list(values)}


def factory_standard():
    raw = Path(__file__).with_name("b2b_factory_standard.md").read_bytes()
    document = raw.decode("utf-8-sig")
    match = re.search(r"^## 执行规则[^\S\r\n]*\r?\n(.*?)(?=^## |\Z)", document, re.M | re.S)
    if not match or not match[1].strip():
        raise ValueError("工厂 B 端脚本规范缺少执行规则")
    return {"title": document.splitlines()[0].removeprefix("# "), "sha256": sha256(raw).hexdigest()}, match[1].strip()


def with_standard(prompt, rules):
    if not rules:
        return prompt
    return f"{prompt}\n\n遵循以下工厂 B 端脚本规范，只执行当前阶段对应的任务。\n{rules}"


def run_model(prompt, data, schema, scratch, model, stage):
    executable = shutil.which("codex")
    if not executable:
        raise ValueError("脚本生成需要已登录的 Codex CLI（PATH 中的 codex）")
    with TemporaryDirectory(prefix="model-", dir=scratch) as temporary:
        cwd = Path(temporary)
        schema_file, output = cwd / "schema.json", cwd / "answer.json"
        workflow.write(schema_file, schema)
        command = [executable, "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
                   "--color", "never", "--sandbox", "read-only", "-c", 'web_search="disabled"',
                   "--output-schema", str(schema_file), "--output-last-message", str(output)]
        if model:
            command.extend(["--model", model])
        result = subprocess.run([*command, "-"], cwd=cwd, input=prompt + "\n\n" + workflow.dump(data),
                                capture_output=True, encoding="utf-8", errors="replace", timeout=600)
        if result.returncode or not output.is_file():
            raise ValueError(f"{stage}失败（Codex CLI 退出码 {result.returncode}），请检查登录状态、网络及模型配置")
        try:
            return workflow.read(output)
        except ValueError as error:
            raise ValueError(f"{stage}未返回可解析的 JSON") from error
