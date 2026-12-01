from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from src.schemas.analysis import AnalysisRequest, AnalysisResult, AnalysisValidationError
from src.schemas.briefs import BriefRequest, BriefResult, BriefValidationError
from src.schemas.research_topics import (
    TopicClassificationRequest,
    TopicClassificationResult,
    TopicSynthesisRequest,
    TopicSynthesisResult,
)


def _parse_json_object(content: str) -> Any:
    text = content.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r"^(?:```)?(?:json)?\s*\r?\n", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\r?\n```\s*$", "", cleaned).strip()
    return json.loads(cleaned)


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


TOPIC_CLASSIFICATION_PROMPT = """你是政经观点议题归类助手。只根据输入的研究议题（含名称与说明）和观点列表进行多对多匹配。
只输出纯 JSON 对象，不要使用 Markdown 代码块包裹。
输出 JSON：{"assignments": [{"viewpoint_id": "<输入UUID>", "topic_ids": ["<输入UUID>", ...]}]}。
规则：
1. viewpoint_id 与 topic_id 必须逐字使用输入给出的 UUID，绝不可编造。
2. 一条观点可以匹配 0 个、1 个或多个议题；不明确或不相关的观点请返回空数组 []，宁缺毋滥，不要强行硬塞。"""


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

    def analyze(self, request: AnalysisRequest) -> AnalysisResult:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(request.model_dump(mode="json"), ensure_ascii=False),
                },
            ],
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        if not isinstance(content, str):
            raise AnalysisValidationError("模型没有返回 JSON 文本")
        try:
            return AnalysisResult.model_validate(_parse_json_object(content))
        except (json.JSONDecodeError, ValidationError) as error:
            raise AnalysisValidationError("模型返回的 JSON 或观点结构无效，未保存原始响应") from error

    def summarize(self, request: BriefRequest) -> BriefResult:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": BRIEF_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(request.model_dump(mode="json"), ensure_ascii=False),
                },
            ],
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        if not isinstance(content, str):
            raise BriefValidationError("模型没有返回 JSON 文本")
        try:
            return BriefResult.model_validate(_parse_json_object(content))
        except (json.JSONDecodeError, ValidationError) as error:
            raise BriefValidationError("简报 JSON 无效或重点缺少观点 ID，未保存原始响应") from error

    def classify_topics(self, request: TopicClassificationRequest) -> TopicClassificationResult:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": TOPIC_CLASSIFICATION_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(request.model_dump(mode="json"), ensure_ascii=False),
                },
            ],
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        if not isinstance(content, str):
            raise AnalysisValidationError("模型没有返回议题归类 JSON 文本")
        try:
            return TopicClassificationResult.model_validate(_parse_json_object(content))
        except (json.JSONDecodeError, ValidationError) as error:
            raise AnalysisValidationError("模型返回的议题归类 JSON 无效") from error

    def synthesize_topic(self, request: TopicSynthesisRequest) -> TopicSynthesisResult:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": TOPIC_SYNTHESIS_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(request.model_dump(mode="json"), ensure_ascii=False),
                },
            ],
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content
        if not isinstance(content, str):
            raise AnalysisValidationError("模型没有返回议题梳理 JSON 文本")
        try:
            return TopicSynthesisResult.model_validate(_parse_json_object(content))
        except (json.JSONDecodeError, ValidationError) as error:
            raise AnalysisValidationError("模型返回的议题梳理 JSON 无效") from error
