import { useState, type FormEvent } from "react";

import { apiClient } from "../../api/client";
import { validateZhihuAnswerUrl } from "../../utils/sourceUrl";
import type { ImportRequestState } from "./useImportRequest";

type ZhihuImportMode = "blogger" | "answer";

function validateZhihuBloggerName(value: string) {
  const name = value.trim();
  if (!name) return "请输入知乎博主名字";
  if (Array.from(name).length > 80) return "知乎博主名字不能超过 80 个字符";
  return null;
}

interface ZhihuImportFormProps {
  request: ImportRequestState;
}

export function ZhihuImportForm({ request }: ZhihuImportFormProps) {
  const [zhihuMode, setZhihuMode] = useState<ZhihuImportMode>("blogger");
  const [zhihuName, setZhihuName] = useState("");
  const [zhihuUrl, setZhihuUrl] = useState("");
  const [zhihuErrors, setZhihuErrors] = useState<Array<{ url: string; error: string }>>([]);
  const [urlError, setUrlError] = useState<string | null>(null);
  const [zhihuNameError, setZhihuNameError] = useState<string | null>(null);

  function importZhihuAnswers(event: FormEvent) {
    event.preventDefault();
    const validationError = validateZhihuBloggerName(zhihuName);
    if (validationError) {
      request.clearFeedback();
      setZhihuNameError(validationError);
      return;
    }
    setZhihuErrors([]);
    void request.submit(async () => {
      const result = await apiClient.importZhihuAnswers(zhihuName.trim());
      setZhihuErrors(result.errors);
      if (result.items.length === 0) {
        request.setError(`未从知乎博主“${result.source.name}”入库任何回答${result.errors.length > 0 ? "，请查看失败原因" : ""}`);
        return false;
      }
      request.setMessage(`已从知乎博主“${result.source.name}”入库 ${result.items.length} 条回答${result.errors.length > 0 ? `，${result.errors.length} 条失败` : ""}；成功内容的观点分析任务已排队`);
      request.setNextSteps(["在任务中心查看观点分析的实际状态，完成后返回“全部更新”阅读回答与观点。"]);
      request.setHasQueuedJobs(true);
      setZhihuName("");
      return true;
    });
  }

  function importZhihuAnswer(event: FormEvent) {
    event.preventDefault();
    const validationError = validateZhihuAnswerUrl(zhihuUrl);
    if (validationError) {
      setUrlError(validationError);
      request.setError(null);
      request.setMessage(null);
      request.setNextSteps([]);
      request.setHasQueuedJobs(false);
      return;
    }
    setZhihuErrors([]);
    void request.submit(async () => {
      const result = await apiClient.importZhihu(zhihuUrl.trim());
      request.setMessage(`已导入知乎回答《${result.title}》，观点分析任务已排队`);
      request.setNextSteps(["在任务中心查看观点分析的实际状态，完成后返回“全部更新”阅读回答与观点。"]);
      request.setHasQueuedJobs(true);
      setZhihuUrl("");
    });
  }

  function selectZhihuMode(nextMode: ZhihuImportMode) {
    setZhihuMode(nextMode);
    request.clearFeedback();
    setUrlError(null);
    setZhihuNameError(null);
    setZhihuErrors([]);
  }

  return (
    <>
      <form
        className="import-form"
        onSubmit={zhihuMode === "blogger" ? importZhihuAnswers : importZhihuAnswer}
        noValidate
        aria-busy={request.busy}
      >
        <div className="zhihu-mode-heading">
          <h3>{zhihuMode === "blogger" ? "按博主名字获取回答" : "按单条回答链接导入"}</h3>
          <button
            type="button"
            className="text-button"
            disabled={request.busy}
            onClick={() => selectZhihuMode(zhihuMode === "blogger" ? "answer" : "blogger")}
          >{zhihuMode === "blogger" ? "按回答链接导入" : "按博主名字导入"}</button>
        </div>
        {zhihuMode === "blogger" ? (
          <>
            <label>
              知乎博主名字
              <input
                value={zhihuName}
                onChange={(event) => {
                  setZhihuName(event.target.value);
                  setZhihuNameError(null);
                  request.setError(null);
                }}
                placeholder="输入知乎上显示的博主名字"
                required
                maxLength={80}
                autoComplete="off"
                aria-invalid={Boolean(zhihuNameError)}
                aria-describedby={`zhihu-name-help${zhihuNameError ? " zhihu-name-error" : ""}`}
              />
            </label>
            <p className="form-note" id="zhihu-name-help">获取该博主最近20条回答。公开回答按文章处理，成功后可在任务中心查看观点分析状态。</p>
            {zhihuNameError && <p className="field-error" id="zhihu-name-error" role="alert">{zhihuNameError}</p>}
          </>
        ) : (
          <>
            <label>
              知乎回答链接
              <input
                type="url"
                value={zhihuUrl}
                onChange={(event) => {
                  setZhihuUrl(event.target.value);
                  setUrlError(null);
                  request.setError(null);
                }}
                placeholder="https://www.zhihu.com/question/…/answer/…"
                required
                inputMode="url"
                autoComplete="url"
                spellCheck={false}
                aria-invalid={Boolean(urlError)}
                aria-describedby={`zhihu-url-help${urlError ? " zhihu-url-error" : ""}`}
              />
            </label>
            <p className="form-note" id="zhihu-url-help">支持公开知乎回答页。导入后按文章生成观点分析，可在任务中心查看实际处理状态。</p>
            {urlError && <p className="field-error" id="zhihu-url-error" role="alert">{urlError}</p>}
          </>
        )}
        <p className="form-note">匿名访问受限时，请在“设置 / 平台登录”登录一次。登录状态会保存在本机并自动复用，无需复制 Cookie。</p>
        <button type="submit" className="primary-button" disabled={request.busy}>
          {request.busy ? "正在导入…" : zhihuMode === "blogger" ? "获取最近 20 条回答" : "导入知乎回答"}
        </button>
      </form>
      {zhihuErrors.length > 0 && (
        <section className="zhihu-import-failures" aria-label="知乎回答失败项">
          <h3>未入库的回答（{zhihuErrors.length}）</h3>
          <ul className="import-results">{zhihuErrors.map((failure) => (
            <li key={failure.url}>
              <span className="import-url">{failure.url}</span>
              <strong className="source-error">导入失败</strong>
              <span className="source-error">{failure.error}</span>
            </li>
          ))}</ul>
        </section>
      )}
    </>
  );
}
