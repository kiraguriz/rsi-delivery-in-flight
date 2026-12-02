# Luna 可以不调用工具就结束一次回复（和官方 Codex 一样）

2026-11-13。用户说：“我觉得可以改成更接近 codex 那样的方式，如果模型需要继续思考就让他先写一句话之后再继续思考呗？”，看过探针结果后说：“好，改吧，改完跑第 3 块”。

## 为什么改

- xhigh 试跑里，原版“写经验”这一步两段都被上游切断：回复全是思考、没调用工具，到第 101 个条目被切掉。
- 原因是我们要求每次回复都必须调用一个工具（`tool_choice=required`）。模型其实已经做完，想用一段话收尾，规则不允许，它就一直想下去。
- [探针](../luna_auto_tool_choice_probe_v1_20261113/RESULT.zh-CN.md)：被切断的请求改成 `auto` 9/9 正常结束；16 个正常回合照样调用工具。

## 改了什么

两处，所有组、所有 Luna 角色一样：

1. **发请求**：带工具的请求写 `tool_choice: "auto"`，不再写 `required`。别的都不变（工具、档位、停止工具、写手）。
2. **收回复**：以前一条回复里没有工具调用，整个位置就当出错停下。现在把它交回框架，算一轮：
   - 框架看到的是模型写的那段话；如果那段话是空的，或者里面写着一个框架会当作动作执行的 JSON，就换成固定的一句“(reply without a tool call)”，不执行任何东西。
   - 框架照它自己的规矩处理：这一轮算一轮（计入每段对话 150 轮的上限），下一轮发它自己的提示，要模型给出一个动作。连着 3 轮都不给动作，是框架自己的“卡住”；原版写经验那一步卡住后会自己接着来。
   - 带工具调用的回复和以前完全一样。拒答、未知的条目类型照旧算坏回复。
   - 被切断的回复仍按 11/12 的规则原样再发，最多两次。

每一条不带工具调用的回复记一行：运行目录 `transport/LUNA_WITHOUT_TOOL_CALL.jsonl`，只记长度和框架看到的是原话还是那句固定的话，不记思考内容。

## 代码

- `__init__.py`：`adopt_client` 给 Luna 客户端加上 `auto`；`adopt_backend` 换掉 CPA 后端（`rsi_share_v33.backend.Backend`）的 `chat`，只改“没有工具调用”这一种情况，其余逐行照抄。Haiku 的后端不是这个类，不受影响。
- 旧目录一行没改；试跑包从第 3 段起接上它（`rsi_ladder_xhigh_trial_v1_20261112/runner.py`）。

## 测试

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider luna_auto_reply_v1_20261113/test_auto_reply.py
```

5 项，不发请求：请求写的是 `auto`；只写话的回复交给框架、下一轮接上框架的提示再调用工具；写着动作的文字和空回复不执行；拒答仍是坏回复；带工具调用的回复和以前一样。
