from __future__ import annotations

import json

from pydantic import ValidationError

from src.schemas.analysis import AnalysisRequest, AnalysisResult, AnalysisValidationError


SYSTEM_PROMPT = """你是政经内容结构化助手。只归纳输入原文，不补充外部事实，不提供投资建议。
输出 JSON：summary 为字符串，viewpoints 为数组，可以为空数组。
每个观点包含 type（interpretation 或 prediction）、topic_label、statement、rationale、
subject（字符串数组）、direction、time_range_start、time_range_end、conditions（字符串数组）、
uncertainty 和 evidence。原文没有的可选字段必须为 null，数组没有内容时为 []。
每条观点必须至少有一条 evidence，evidence_id 只能使用输入给出的 ID，quote 必须是该 ID
原文中逐字存在的片段。视频时间由系统从原始转写段获取，不要生成时间。
prediction 必须保留原文条件与不确定性，不得把多位作者的观点合并为统一结论。
所有内容均为 AI 归纳，不要冒充原作者原话。"""


class OpenAICompatibleProvider:
    provider = "openai_compatible"
    prompt_version = "analysis-v1"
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
            return AnalysisResult.model_validate(json.loads(content))
        except (json.JSONDecodeError, ValidationError) as error:
            raise AnalysisValidationError("模型返回的 JSON 或观点结构无效，未保存原始响应") from error
