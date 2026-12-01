import { useState, type FormEvent } from "react";

import { apiClient } from "../api/client";
import type { ResearchTopic } from "../api/types";
import { useDialogAccessibility } from "../hooks/useDialogAccessibility";

interface CreateEditTopicDialogProps {
  topic?: ResearchTopic | null;
  seedContentId?: string;
  seedViewpointId?: string;
  initialName?: string;
  onClose: () => void;
  onSaved: (topic: ResearchTopic, backfillJobId: string | null) => void;
}

export function CreateEditTopicDialog({
  topic = null,
  seedContentId,
  seedViewpointId,
  initialName = "",
  onClose,
  onSaved,
}: CreateEditTopicDialogProps) {
  const isEdit = Boolean(topic);
  const [name, setName] = useState(topic?.name ?? initialName);
  const [description, setDescription] = useState(topic?.description ?? "");
  const [rescan, setRescan] = useState(!isEdit);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setError("请输入议题名称");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const response = isEdit && topic
        ? await apiClient.updateResearchTopic(topic.id, {
            name: trimmed,
            description: description.trim(),
            rescan,
          })
        : await apiClient.createResearchTopic({
            name: trimmed,
            description: description.trim(),
            seedContentId,
            seedViewpointId,
            autoBackfill: rescan,
          });
      onSaved(response.topic, response.backfill_job_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "保存议题失败，请重试");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dialog-backdrop">
      <section
        className="dialog topic-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="topic-dialog-title"
        ref={dialogRef}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-heading">
          <div>
            <p className="eyebrow">研究议题</p>
            <h2 id="topic-dialog-title">{isEdit ? "编辑研究议题" : "新建研究议题"}</h2>
          </div>
          <button type="button" className="text-button" onClick={onClose}>关闭</button>
        </div>

        <form className="topic-dialog-form" onSubmit={submit}>
          <label>
            议题名称
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：A股流动性与稳市政策"
              required
              data-autofocus
            />
          </label>
          <label>
            关键词 / 说明（可选，帮助 AI 归类）
            <input
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="例如：融资融券、央行流动性、平准基金、成交放量"
            />
          </label>
          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={rescan}
              onChange={(event) => setRescan(event.target.checked)}
            />
            {isEdit ? "保存后重新回扫历史观点（不覆盖手动调整）" : "创建后自动回扫历史观点"}
          </label>
          {error && <p className="error-message" role="alert">{error}</p>}
          <div className="inline-actions">
            <button type="submit" className="primary-button" disabled={busy}>
              {busy ? "正在保存…" : isEdit ? "保存修改" : rescan ? "创建并回扫历史" : "创建议题"}
            </button>
            <button type="button" className="secondary-button" onClick={onClose} disabled={busy}>取消</button>
          </div>
        </form>
      </section>
    </div>
  );
}

interface AssignTopicDialogProps {
  mode: "content" | "viewpoint";
  targetId: string;
  targetTitle: string;
  selectedTopicIds: string[];
  topics: ResearchTopic[];
  onClose: () => void;
  onChanged: () => void;
  onCreateFromSeed: () => void;
}

export function AssignTopicDialog({
  mode,
  targetId,
  targetTitle,
  selectedTopicIds,
  topics,
  onClose,
  onChanged,
  onCreateFromSeed,
}: AssignTopicDialogProps) {
  const [selected, setSelected] = useState<Set<string>>(() => new Set(selectedTopicIds));
  const [busyTopicId, setBusyTopicId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);

  async function toggle(topicId: string) {
    const isCurrentlySelected = selected.has(topicId);
    setBusyTopicId(topicId);
    setError(null);
    try {
      if (mode === "content") {
        if (isCurrentlySelected) await apiClient.unassignContentTopic(targetId, topicId);
        else await apiClient.assignContentTopic(targetId, topicId);
      } else {
        if (isCurrentlySelected) await apiClient.unassignViewpointTopic(targetId, topicId);
        else await apiClient.assignViewpointTopic(targetId, topicId);
      }
      setSelected((current) => {
        const next = new Set(current);
        if (isCurrentlySelected) next.delete(topicId);
        else next.add(topicId);
        return next;
      });
      onChanged();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "归属更新失败，请重试");
    } finally {
      setBusyTopicId(null);
    }
  }

  return (
    <div className="dialog-backdrop">
      <section
        className="dialog topic-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="assign-topic-title"
        ref={dialogRef}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-heading">
          <div>
            <p className="eyebrow">{mode === "content" ? "按视频归档" : "单条论点归档"}</p>
            <h2 id="assign-topic-title">归入研究议题</h2>
          </div>
          <button type="button" className="text-button" onClick={onClose}>关闭</button>
        </div>
        <p className="muted">「{targetTitle}」可同时关联多个研究议题；移出后将保留在观点池，且不会被 AI 自动重新归入。</p>
        {error && <p className="error-message" role="alert">{error}</p>}
        <div className="assign-topic-list">
          {topics.map((topic) => (
            <label className="assign-topic-row" key={topic.id}>
              <span>{topic.name}</span>
              <input
                type="checkbox"
                aria-label={topic.name}
                checked={selected.has(topic.id)}
                disabled={busyTopicId !== null}
                onChange={() => void toggle(topic.id)}
              />
            </label>
          ))}
          {topics.length === 0 && <p className="muted">当前还没有研究议题，可直接基于此内容新建一个。</p>}
        </div>
        <div className="inline-actions assign-dialog-footer">
          <button type="button" className="secondary-button" onClick={onCreateFromSeed}>+ 以此新建议题</button>
          <button type="button" className="primary-button" onClick={onClose}>完成</button>
        </div>
      </section>
    </div>
  );
}
