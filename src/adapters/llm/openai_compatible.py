from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from src.core.sanitize import sanitize_error
from src.logging_config import get_logger
from src.schemas.analysis import AnalysisRequest, AnalysisResult, AnalysisValidationError
from src.schemas.briefs import BriefRequest, BriefResult, BriefValidationError
from src.schemas.research_topics import (
    TopicClassificationRequest,
    TopicClassificationResult,
    TopicSynthesisRequest,
    TopicSynthesisResult,
    ViewpointAssignment,
)

logger = get_logger("llm")


def _parse_json_object(content: str) -> Any:
    text = content.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r"^(?:```)?(?:json)?\s*\r?\n", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\r?\n```\s*$", "", cleaned).strip()
    return json.loads(cleaned)


def _extract_completion_text(response: Any) -> str | None:
    if hasattr(response, "choices"):
        choices = response.choices or []
        if not choices:
            return None
        message = getattr(choices[0], "message", None)
        return getattr(message, "content", None)

    parts: list[str] = []
    saw_text = False
    try:
        for chunk in response:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0], "delta", None)
            if delta is None:
                continue
            piece = getattr(delta, "content", None)
            if isinstance(piece, str):
                saw_text = True
                parts.append(piece)
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()
    return "".join(parts) if saw_text else None


BRIEF_SYSTEM_PROMPT = """你是个人政经研究简报助手。只能根据输入的结构化观点归纳，不能引入外部事实或投资建议。
只输出纯 JSON 对象，不要使用 Markdown 代码块包裹。
输出 JSON：summary 为当日观点概览，highlights 为重点数组。
每个 highlight 包含 text 和 viewpoint_id；viewpoint_id 必须逐字使用输入提供的某一个 UUID，
不可编造、省略或合并成无来源的跨作者结论。统计数量由系统计算，不要输出统计字段。
所有内容必须明确是 AI 对作者观点的归纳，而非事实断言或原作者原话。"""


SYSTEM_PROMPT = """你是政经内容结构化助手。只归纳输入原文，不补充外部事实，不提供投资建议。
只输出纯 JSON 对象，不要使用 Markdown 代码块包裹。
输出 JSON：summary 为字符串，core_takeaway 为可选字符串（用 1 句话概括本期内容最核心主观点，尽量控制在 36 字以内；若原文没有明确观点可为 null），viewpoints 为数组，可以为空数组。
每个观点包含 type（interpretation 或 prediction）、topic_label、statement、rationale、
subject（字符串数组）、direction、time_range_start、time_range_end、conditions（字符串数组）、
uncertainty 和 evidence。原文没有的可选字段必须为 null，数组没有内容时为 []。
topic_label 用简明短标题概括该观点（约 8–20 字，体现核心对象与角度，供人工浏览启发）；
subject 仅提取具体政经/行业/资产/机构/地区实体，不要填写“讲述者”“作者本人”“观众”“网友”等口语角色词。
每条观点必须至少有一条 evidence，evidence_id 只能使用输入给出的 ID，quote 必须是该 ID
原文中逐字存在的片段。视频时间由系统从原始转写段获取，不要生成时间。
prediction 必须保留原文条件与不确定性，不得把多位作者的观点合并为统一结论。
所有内容均为 AI 归纳，不要冒充原作者原话。"""


SINGLE_TOPIC_CLASSIFICATION_PROMPT = """你是政经观点议题归类助手。判断下方带编号的观点中，哪些明确属于目标研究议题。
只输出纯 JSON 对象，不要使用 Markdown 代码块包裹。
输出格式：{"matched": [1, 3, 7]}
规则：
1. 只输出命中的观点正整数编号，未命中的不要输出；若全部未命中请输出 {"matched": []}。
2. 宁缺毋滥，不明确或不相关的观点不要强行归入。"""


TOPIC_CLASSIFICATION_PROMPT = """你是政经观点议题归类助手。根据编号后的研究议题清单与观点清单，判断每条观点属于哪些议题。
只输出纯 JSON 对象，不要使用 Markdown 代码块包裹。
输出格式：{"matches": {"1": [1, 2], "4": [2]}}
规则：
1. 键为命中的观点编号字符串，值为命中的议题正整数编号数组。
2. 只输出至少命中 1 个议题的观点，未命中的观点直接省略不要输出；若全部未命中请输出 {"matches": {}}。
3. 宁缺毋滥，不明确或不相关的观点不要强行归入。"""


TOPIC_SYNTHESIS_PROMPT = """你是个人政经研究台演变梳理助手。只能根据输入的结构化观点梳理同一研究议题下的时间演变、共识、分歧与风险边界，不得引入外部事实，不得把不同博主强行合并成统一标准答案，不得提供投资建议。
只输出纯 JSON 对象，不要使用 Markdown 代码块包裹。
输出 JSON：{"items": [{"label": "演变主线|核心共识|主要分歧|风险边界", "text": "简明归纳文本", "viewpoint_ids": ["<输入UUID>"]}]}。
规则：
1. 每条 item 必须至少引用 1 个来自输入的 viewpoint_id，绝不可编造。
2. 明确标出观点来源与时间脉络，保持中立研究口吻。"""


class OpenAICompatibleProvider:
    provider = "openai_compatible"
    prompt_version = "analysis-v2"
    schema_version = "viewpoints-v1"

    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    def _request_json_text(
        self,
        system_prompt: str,
        user_content: str,
        *,
        empty_error_cls: type[Exception],
        empty_error_message: str,
    ) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            response_format={"type": "json_object"},
            stream=True,
        )
        content = _extract_completion_text(response)
        if not isinstance(content, str):
            raise empty_error_cls(empty_error_message)
        return content

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        content = self._request_json_text(
            SYSTEM_PROMPT,
            json.dumps(request.model_dump(mode="json"), ensure_ascii=False),
            empty_error_cls=AnalysisValidationError,
            empty_error_message="模型没有返回 JSON 文本",
        )
        try:
            return AnalysisResult.model_validate(_parse_json_object(content))
        except (json.JSONDecodeError, ValidationError) as error:
            logger.warning(
                "llm.invalid_response op=analyze error_type=%s detail=%s",
                type(error).__name__,
                sanitize_error(error),
            )
            raise AnalysisValidationError("模型返回的 JSON 或观点结构无效，未保存原始响应") from error

    def summarize(self, request: BriefRequest) -> BriefResult:
        content = self._request_json_text(
            BRIEF_SYSTEM_PROMPT,
            json.dumps(request.model_dump(mode="json"), ensure_ascii=False),
            empty_error_cls=BriefValidationError,
            empty_error_message="模型没有返回 JSON 文本",
        )
        try:
            return BriefResult.model_validate(_parse_json_object(content))
        except (json.JSONDecodeError, ValidationError) as error:
            logger.warning(
                "llm.invalid_response op=summarize error_type=%s detail=%s",
                type(error).__name__,
                sanitize_error(error),
            )
            raise BriefValidationError("简报 JSON 无效或重点缺少观点 ID，未保存原始响应") from error

    @staticmethod
    def _compact_viewpoint_line(index: int, vp) -> str:
        title = (vp.content_title or "").strip()[:32]
        stmt = (vp.statement or "").strip()[:120]
        entities = f" [{','.join(vp.subject[:4])}]" if vp.subject else ""
        return f"{index}. 《{title}》 {vp.topic_label}：{stmt}{entities}"

    @staticmethod
    def _parse_positive_int(raw: Any, max_val: int, label: str) -> int:
        if isinstance(raw, bool):
            raise AnalysisValidationError(f"模型返回了无效的{label}编号")
        try:
            idx = int(raw)
        except (TypeError, ValueError) as error:
            raise AnalysisValidationError(f"模型返回了无效的{label}编号") from error
        if not 1 <= idx <= max_val:
            raise AnalysisValidationError(f"模型返回了越界的{label}编号：{idx}")
        return idx

    def classify_topics(self, request: TopicClassificationRequest) -> TopicClassificationResult:
        if not request.topics or not request.viewpoints:
            return TopicClassificationResult(assignments=[])

        vp_lines = [self._compact_viewpoint_line(i, vp) for i, vp in enumerate(request.viewpoints, start=1)]
        if len(request.topics) == 1:
            topic = request.topics[0]
            topic_desc = f"（说明：{topic.description}）" if topic.description else ""
            user_prompt = f"目标研究议题：{topic.name}{topic_desc}\n\n待筛选观点：\n" + "\n".join(vp_lines)
            system_prompt = SINGLE_TOPIC_CLASSIFICATION_PROMPT
        else:
            topic_lines = [
                f"{i}. {t.name}" + (f"（{t.description}）" if t.description else "")
                for i, t in enumerate(request.topics, start=1)
            ]
            user_prompt = "研究议题清单：\n" + "\n".join(topic_lines) + "\n\n待归类观点：\n" + "\n".join(vp_lines)
            system_prompt = TOPIC_CLASSIFICATION_PROMPT

        content = self._request_json_text(
            system_prompt,
            user_prompt,
            empty_error_cls=AnalysisValidationError,
            empty_error_message="模型没有返回议题归类 JSON 文本",
        )
        try:
            parsed = _parse_json_object(content)
        except json.JSONDecodeError as error:
            logger.warning(
                "llm.invalid_response op=classify_topics error_type=%s detail=%s",
                type(error).__name__,
                sanitize_error(error),
            )
            raise AnalysisValidationError("模型返回的议题归类 JSON 无效") from error
        if not isinstance(parsed, dict):
            raise AnalysisValidationError("模型返回的议题归类 JSON 必须是对象")

        if len(request.topics) == 1:
            raw_matched = parsed.get("matched")
            if not isinstance(raw_matched, list):
                raise AnalysisValidationError("模型返回的 matched 字段无效")
            topic_id = request.topics[0].id
            seen: set[int] = set()
            assignments: list[ViewpointAssignment] = []
            for item in raw_matched:
                idx = self._parse_positive_int(item, len(request.viewpoints), "观点")
                if idx in seen:
                    continue
                seen.add(idx)
                assignments.append(
                    ViewpointAssignment(viewpoint_id=request.viewpoints[idx - 1].id, topic_ids=[topic_id])
                )
            return TopicClassificationResult(assignments=assignments)

        raw_matches = parsed.get("matches")
        if not isinstance(raw_matches, dict):
            raise AnalysisValidationError("模型返回的 matches 字段无效")
        assignments = []
        for raw_vp_idx, raw_topic_idxs in raw_matches.items():
            vp_idx = self._parse_positive_int(raw_vp_idx, len(request.viewpoints), "观点")
            if not isinstance(raw_topic_idxs, list):
                raise AnalysisValidationError("模型返回的议题编号列表无效")
            topic_ids = []
            seen_t: set[int] = set()
            for raw_tid in raw_topic_idxs:
                t_idx = self._parse_positive_int(raw_tid, len(request.topics), "议题")
                if t_idx in seen_t:
                    continue
                seen_t.add(t_idx)
                topic_ids.append(request.topics[t_idx - 1].id)
            if topic_ids:
                assignments.append(
                    ViewpointAssignment(viewpoint_id=request.viewpoints[vp_idx - 1].id, topic_ids=topic_ids)
                )
        return TopicClassificationResult(assignments=assignments)

    def synthesize_topic(self, request: TopicSynthesisRequest) -> TopicSynthesisResult:
        content = self._request_json_text(
            TOPIC_SYNTHESIS_PROMPT,
            json.dumps(request.model_dump(mode="json"), ensure_ascii=False),
            empty_error_cls=AnalysisValidationError,
            empty_error_message="模型没有返回议题梳理 JSON 文本",
        )
        try:
            return TopicSynthesisResult.model_validate(_parse_json_object(content))
        except (json.JSONDecodeError, ValidationError) as error:
            logger.warning(
                "llm.invalid_response op=synthesize_topic error_type=%s detail=%s",
                type(error).__name__,
                sanitize_error(error),
            )
            raise AnalysisValidationError("模型返回的议题梳理 JSON 无效") from error
