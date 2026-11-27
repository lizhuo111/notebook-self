import { useState, type KeyboardEvent } from "react";

import { useDialogAccessibility } from "../../hooks/useDialogAccessibility";
import { useImportRequest } from "./useImportRequest";
import { LocalImportForm } from "./LocalImportForm";
import { VideoImportForm } from "./VideoImportForm";
import { WechatImportForm } from "./WechatImportForm";
import { ZhihuImportForm } from "./ZhihuImportForm";

type ImportKind = "video" | "wechat" | "zhihu" | "local";

const importTabs = [
  ["video", "单个视频"],
  ["wechat", "公众号文章"],
  ["zhihu", "知乎回答"],
  ["local", "本地文章"],
] as const;

interface ImportDialogProps {
  onClose: () => void;
  onImported: () => void;
  onShowJobs: () => void;
}

export function ImportDialog({ onClose, onImported, onShowJobs }: ImportDialogProps) {
  const [kind, setKind] = useState<ImportKind>("video");
  const request = useImportRequest(onImported);
  const { dialogRef, onKeyDown } = useDialogAccessibility(onClose);

  function selectKind(nextKind: ImportKind) {
    setKind(nextKind);
    request.clearFeedback();
  }

  function navigateTabs(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let nextIndex: number | null = null;
    if (event.key === "ArrowRight") nextIndex = (index + 1) % importTabs.length;
    if (event.key === "ArrowLeft") nextIndex = (index - 1 + importTabs.length) % importTabs.length;
    if (event.key === "Home") nextIndex = 0;
    if (event.key === "End") nextIndex = importTabs.length - 1;
    if (nextIndex === null) return;
    event.preventDefault();
    const nextKind = importTabs[nextIndex][0];
    selectKind(nextKind);
    event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>("[role='tab']")[nextIndex]?.focus();
  }

  return (
    <div className="dialog-backdrop">
      <section
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="import-dialog-title"
        ref={dialogRef}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="dialog-heading">
          <div><p className="eyebrow">添加到研究台</p><h2 id="import-dialog-title">导入内容</h2></div>
          <button type="button" className="text-button" onClick={onClose} aria-label="关闭导入">关闭</button>
        </div>
        <div className="import-tabs" role="tablist" aria-label="导入类型">
          {importTabs.map(([value, label], index) => (
            <button
              key={value}
              type="button"
              role="tab"
              id={`tab-${value}`}
              aria-selected={kind === value}
              aria-controls={`panel-${value}`}
              tabIndex={kind === value ? 0 : -1}
              onClick={() => selectKind(value)}
              onKeyDown={(event) => navigateTabs(event, index)}
            >{label}</button>
          ))}
        </div>
        <div role="tabpanel" id={`panel-${kind}`} aria-labelledby={`tab-${kind}`}>
          {kind === "video" && <VideoImportForm request={request} />}
          {kind === "wechat" && <WechatImportForm request={request} />}
          {kind === "zhihu" && <ZhihuImportForm request={request} />}
          {kind === "local" && <LocalImportForm request={request} />}
        </div>
        {request.feedback.message && (
          <div className="import-success">
            <p className="success-message" role="status">{request.feedback.message}</p>
            {request.feedback.nextSteps.length > 0 && (
              <div className="next-steps">
                <h3>接下来</h3>
                <ol>{request.feedback.nextSteps.map((step) => <li key={step}>{step}</li>)}</ol>
                {request.feedback.hasQueuedJobs && <button type="button" className="secondary-button" onClick={onShowJobs}>查看任务中心</button>}
              </div>
            )}
          </div>
        )}
        {request.feedback.error && <div className="error-message" role="alert">{request.feedback.error}</div>}
      </section>
    </div>
  );
}
