import { useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { Evidence, Viewpoint, ViewpointUpdate } from "../api/types";

interface ViewpointEditFormProps {
  viewpoint: Viewpoint;
  availableEvidence?: Evidence[];
  onSaved: () => void;
  onCancel: () => void;
}

function optional(value: string): string | null {
  const trimmed = value.trim();
  return trimmed || null;
}

function lines(value: string): string[] {
  return value.split("\n").map((item) => item.trim()).filter(Boolean);
}

export function ViewpointEditForm({ viewpoint, availableEvidence = viewpoint.evidence, onSaved, onCancel }: ViewpointEditFormProps) {
  const [type, setType] = useState(viewpoint.type);
  const [topicLabel, setTopicLabel] = useState(viewpoint.topic_label);
  const [statement, setStatement] = useState(viewpoint.statement);
  const [rationale, setRationale] = useState(viewpoint.rationale ?? "");
  const [subject, setSubject] = useState(viewpoint.subject.join("\n"));
  const [direction, setDirection] = useState(viewpoint.direction ?? "");
  const [timeStart, setTimeStart] = useState(viewpoint.time_range_start ?? "");
  const [timeEnd, setTimeEnd] = useState(viewpoint.time_range_end ?? "");
  const [conditions, setConditions] = useState(viewpoint.conditions.join("\n"));
  const [uncertainty, setUncertainty] = useState(viewpoint.uncertainty ?? "");
  const [evidenceEdits, setEvidenceEdits] = useState<ViewpointUpdate["evidence"]>(
    viewpoint.evidence.map((item) => ({ evidence_id: item.evidence_key, quote: item.quote })),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function chooseEvidence(index: number, evidenceId: string) {
    const source = availableEvidence.find((item) => item.evidence_key === evidenceId);
    setEvidenceEdits((current) => current.map((item, itemIndex) => itemIndex === index
      ? { evidence_id: evidenceId, quote: source?.quote ?? item.quote }
      : item));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    const update: ViewpointUpdate = {
      type,
      topic_label: topicLabel.trim(),
      statement: statement.trim(),
      rationale: optional(rationale),
      subject: lines(subject),
      direction: optional(direction),
      time_range_start: optional(timeStart),
      time_range_end: optional(timeEnd),
      conditions: lines(conditions),
      uncertainty: optional(uncertainty),
      evidence: evidenceEdits,
    };
    try {
      await apiClient.updateViewpoint(viewpoint.id, update);
      onSaved();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "观点保存失败，请重试");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="viewpoint-edit-form" onSubmit={submit}>
      <p className="form-note">保存会覆盖当前观点，不保留编辑历史或 AI 原始版本。原内容链接不变。</p>
      <label htmlFor={`viewpoint-type-${viewpoint.id}`}>观点类型
        <select id={`viewpoint-type-${viewpoint.id}`} value={type} onChange={(event) => setType(event.target.value as Viewpoint["type"])}>
          <option value="interpretation">信息解读</option>
          <option value="prediction">未来研判</option>
        </select>
      </label>
      <label htmlFor={`topic-${viewpoint.id}`}>主题
        <input id={`topic-${viewpoint.id}`} required value={topicLabel} onChange={(event) => setTopicLabel(event.target.value)} />
      </label>
      <label htmlFor={`statement-${viewpoint.id}`}>观点陈述
        <textarea id={`statement-${viewpoint.id}`} required rows={4} value={statement} onChange={(event) => setStatement(event.target.value)} />
      </label>
      <label htmlFor={`rationale-${viewpoint.id}`}>论据
        <textarea id={`rationale-${viewpoint.id}`} rows={3} value={rationale} onChange={(event) => setRationale(event.target.value)} />
      </label>
      <label htmlFor={`subject-${viewpoint.id}`}>涉及对象（每行一项）
        <textarea id={`subject-${viewpoint.id}`} rows={2} value={subject} onChange={(event) => setSubject(event.target.value)} />
      </label>
      <label htmlFor={`direction-${viewpoint.id}`}>方向
        <input id={`direction-${viewpoint.id}`} value={direction} onChange={(event) => setDirection(event.target.value)} />
      </label>
      <div className="form-columns">
        <label htmlFor={`time-start-${viewpoint.id}`}>时间范围开始
          <input id={`time-start-${viewpoint.id}`} value={timeStart} onChange={(event) => setTimeStart(event.target.value)} />
        </label>
        <label htmlFor={`time-end-${viewpoint.id}`}>时间范围结束
          <input id={`time-end-${viewpoint.id}`} value={timeEnd} onChange={(event) => setTimeEnd(event.target.value)} />
        </label>
      </div>
      <label htmlFor={`conditions-${viewpoint.id}`}>成立条件（每行一项）
        <textarea id={`conditions-${viewpoint.id}`} rows={2} value={conditions} onChange={(event) => setConditions(event.target.value)} />
      </label>
      <label htmlFor={`uncertainty-${viewpoint.id}`}>不确定性
        <textarea id={`uncertainty-${viewpoint.id}`} rows={2} value={uncertainty} onChange={(event) => setUncertainty(event.target.value)} />
      </label>
      <fieldset>
        <legend>当前证据</legend>
        {evidenceEdits.map((edit, index) => (
          <div className="evidence-editor" key={viewpoint.evidence[index].id}>
            <label htmlFor={`evidence-location-${viewpoint.evidence[index].id}`}>证据位置 {index + 1}
              <select
                id={`evidence-location-${viewpoint.evidence[index].id}`}
                value={edit.evidence_id}
                onChange={(event) => chooseEvidence(index, event.target.value)}
              >
                {!availableEvidence.some((item) => item.evidence_key === edit.evidence_id) && <option value={edit.evidence_id}>{edit.evidence_id}</option>}
                {availableEvidence.map((source) => (
                  <option value={source.evidence_key} key={source.evidence_key}>
                    {source.paragraph_index !== null ? `第 ${source.paragraph_index + 1} 段` : `${source.start_ms ?? 0} ms · ${source.quote.slice(0, 30)}`}
                  </option>
                ))}
              </select>
            </label>
            <label htmlFor={`evidence-quote-${viewpoint.evidence[index].id}`}>证据引文 {index + 1}
              <textarea
                id={`evidence-quote-${viewpoint.evidence[index].id}`}
                rows={3}
                required
                value={edit.quote}
                onChange={(event) => setEvidenceEdits((current) => current.map((item, itemIndex) => itemIndex === index ? { ...item, quote: event.target.value } : item))}
              />
            </label>
          </div>
        ))}
        <p className="form-note">更换位置后会采用该段原文；引文必须是所选段落中的真实文字。</p>
      </fieldset>
      {error && <p role="alert" className="error-message">{error}</p>}
      <div className="inline-actions">
        <button type="submit" className="primary-button" disabled={saving}>{saving ? "正在保存…" : "保存当前版本"}</button>
        <button type="button" className="secondary-button" onClick={onCancel} disabled={saving}>取消编辑</button>
      </div>
    </form>
  );
}
