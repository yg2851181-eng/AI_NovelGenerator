# novel_generator/novel_logic.py
# -*- coding: utf-8 -*-
"""
中央总控模块：协调生成、质检、世界观记忆、状态存储等流程。

该模块对照前端 useNovelLogic/useGenerationEngine/useJuryReview/useWorldBuilding/
useBatchTools/useNovelStorage/useNovelState/utils 的职责，在当前 Python 架构中提供
可复用的统一编排入口。
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from llm_adapters import create_llm_adapter
from novel_generator.chapter import build_chapter_prompt
from novel_generator.common import invoke_with_cleaning
from novel_generator.finalization import autoPolishDraft
from utils import read_file, save_string_to_txt

logging.basicConfig(
    filename='app.log',
    filemode='a',
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

JURY_REVIEW_PROMPT = """\
你是小说质检评审团，请对【初稿】给出评审结论：PASS / POLISH / RESTRUCT。

评审标准：
1) 冲突强度：每个场景是否有对抗推进。
2) 节奏：是否拖沓，是否出现钩子。
3) 画面感：是否以可拍摄动作和物理细节驱动。
4) AI痕迹：是否有总结、说教、解释性语句。

输出格式严格为：
VERDICT: <PASS|POLISH|RESTRUCT>
REASONS:
- <理由1>
- <理由2>
TEXT:
<若VERDICT=PASS则原文返回；若POLISH/RESTRUCT则输出处理后全文>

【章节上下文】
{chapter_context}

【初稿】
{draft_text}
"""

WORLD_EXTRACT_PROMPT = """\
请从以下章节中提取“可持续复用”的世界观记忆，输出 JSON：
{
  "characters": ["角色A", "角色B"],
  "items": ["关键道具"],
  "locations": ["地点"],
  "rules": ["世界规则或限制"],
  "open_loops": ["未解决冲突"]
}
只输出 JSON，不要解释。

章节文本：
{chapter_text}
"""


@dataclass
class NovelState:
    """全局状态：可供 UI 或批量工具直接持有与序列化。"""
    chapter_outputs: Dict[int, str] = field(default_factory=dict)
    jury_results: Dict[int, str] = field(default_factory=dict)
    world_memory: Dict[str, List[str]] = field(default_factory=lambda: {
        "characters": [],
        "items": [],
        "locations": [],
        "rules": [],
        "open_loops": []
    })
    logs: List[str] = field(default_factory=list)
    stop_signal: bool = False


class NovelLogicController:
    """中央总控（对应 useNovelLogic）：统一调度生成、质检、记忆、存储。"""

    def __init__(self, filepath: str, max_state_bytes: int = 2 * 1024 * 1024):
        self.filepath = filepath
        self.max_state_bytes = max_state_bytes
        self.state = NovelState()

    # utils: addLog
    def add_log(self, message: str) -> None:
        timestamp = datetime.now().strftime('%H:%M:%S')
        self.state.logs.append(f"[{timestamp}] {message}")

    # storage/state: handleSmartSave
    def handle_smart_save(self) -> None:
        state_path = os.path.join(self.filepath, "novel_logic_state.json")
        payload = json.dumps(self.state.__dict__, ensure_ascii=False)
        if len(payload.encode("utf-8")) > self.max_state_bytes:
            self.state.stop_signal = True
            raise RuntimeError("状态体积超限，已触发 stop_signal 并终止后续 API。")
        save_string_to_txt(payload, state_path)

    # jury review
    def jury_review(
        self,
        chapter_context: str,
        draft_text: str,
        interface_format: str,
        api_key: str,
        base_url: str,
        model_name: str,
        temperature: float,
        max_tokens: int,
        timeout: int = 600
    ) -> Tuple[str, str]:
        llm = create_llm_adapter(
            interface_format=interface_format,
            base_url=base_url,
            model_name=model_name,
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout
        )
        reviewed = invoke_with_cleaning(llm, JURY_REVIEW_PROMPT.format(
            chapter_context=chapter_context,
            draft_text=draft_text
        ))
        verdict = "PASS"
        if "VERDICT:" in reviewed:
            line = reviewed.splitlines()[0].strip().upper()
            if "POLISH" in line:
                verdict = "POLISH"
            elif "RESTRUCT" in line:
                verdict = "RESTRUCT"
        text = reviewed
        if "TEXT:" in reviewed:
            text = reviewed.split("TEXT:", 1)[1].strip()
        return verdict, (text if text else draft_text)

    # world building memory
    def update_world_memory(
        self,
        chapter_text: str,
        interface_format: str,
        api_key: str,
        base_url: str,
        model_name: str,
        max_tokens: int,
        timeout: int = 600
    ) -> None:
        llm = create_llm_adapter(
            interface_format=interface_format,
            base_url=base_url,
            model_name=model_name,
            api_key=api_key,
            temperature=0.2,
            max_tokens=max_tokens,
            timeout=timeout
        )
        extracted = invoke_with_cleaning(llm, WORLD_EXTRACT_PROMPT.format(chapter_text=chapter_text))
        try:
            data = json.loads(extracted)
        except Exception:
            self.add_log("世界观提取 JSON 解析失败，跳过本次写入。")
            return

        for key in self.state.world_memory.keys():
            incoming = data.get(key, []) if isinstance(data, dict) else []
            merged = list(dict.fromkeys(self.state.world_memory[key] + incoming))
            self.state.world_memory[key] = merged[-200:]

    # batch tools
    def batch_refresh_summaries(self) -> List[str]:
        chapters_dir = os.path.join(self.filepath, "chapters")
        if not os.path.exists(chapters_dir):
            return []
        chapter_files = sorted(
            [f for f in os.listdir(chapters_dir) if f.startswith("chapter_") and f.endswith(".txt")],
            key=lambda x: int(x.replace("chapter_", "").replace(".txt", ""))
        )
        report = []
        for fname in chapter_files:
            content = read_file(os.path.join(chapters_dir, fname)).strip()
            report.append(f"{fname}: {len(content)} chars")
        return report

    # generation engine end-to-end
    def generate_with_pipeline(
        self,
        novel_number: int,
        word_number: int,
        user_guidance: str,
        characters_involved: str,
        key_items: str,
        scene_location: str,
        time_constraint: str,
        embedding_api_key: str,
        embedding_url: str,
        embedding_interface_format: str,
        embedding_model_name: str,
        embedding_retrieval_k: int,
        interface_format: str,
        api_key: str,
        base_url: str,
        model_name: str,
        temperature: float,
        max_tokens: int,
        timeout: int = 600
    ) -> str:
        if self.state.stop_signal:
            raise RuntimeError("stop_signal 已触发，禁止继续生成。")

        prompt = build_chapter_prompt(
            api_key=api_key,
            base_url=base_url,
            model_name=model_name,
            filepath=self.filepath,
            novel_number=novel_number,
            word_number=word_number,
            temperature=temperature,
            user_guidance=user_guidance,
            characters_involved=characters_involved,
            key_items=key_items,
            scene_location=scene_location,
            time_constraint=time_constraint,
            embedding_api_key=embedding_api_key,
            embedding_url=embedding_url,
            embedding_interface_format=embedding_interface_format,
            embedding_model_name=embedding_model_name,
            embedding_retrieval_k=embedding_retrieval_k,
            interface_format=interface_format,
            max_tokens=max_tokens,
            timeout=timeout
        )
        llm = create_llm_adapter(
            interface_format=interface_format,
            base_url=base_url,
            model_name=model_name,
            api_key=api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout
        )
        draft = invoke_with_cleaning(llm, prompt)

        chapter_context = f"第{novel_number}章，目标字数{word_number}。"
        verdict, reviewed_text = self.jury_review(
            chapter_context=chapter_context,
            draft_text=draft,
            interface_format=interface_format,
            api_key=api_key,
            base_url=base_url,
            model_name=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout
        )

        if verdict in {"POLISH", "RESTRUCT"}:
            reviewed_text = autoPolishDraft(
                draft_text=reviewed_text,
                chapter_context=chapter_context,
                interface_format=interface_format,
                api_key=api_key,
                base_url=base_url,
                model_name=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=timeout
            )

        self.state.chapter_outputs[novel_number] = reviewed_text
        self.state.jury_results[novel_number] = verdict

        self.update_world_memory(
            chapter_text=reviewed_text,
            interface_format=interface_format,
            api_key=api_key,
            base_url=base_url,
            model_name=model_name,
            max_tokens=max_tokens,
            timeout=timeout
        )
        if novel_number % 5 == 0:
            self._cleanup_world_memory()
        self.handle_smart_save()
        self.add_log(f"第{novel_number}章完成，评审结论={verdict}")
        return reviewed_text

    def _cleanup_world_memory(self) -> None:
        for key in self.state.world_memory.keys():
            self.state.world_memory[key] = self.state.world_memory[key][-120:]

