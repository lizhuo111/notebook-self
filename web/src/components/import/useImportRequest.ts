import { useCallback, useState } from "react";

export interface ImportFeedback {
  message: string | null;
  nextSteps: string[];
  hasQueuedJobs: boolean;
  error: string | null;
}

export interface ImportRequestState {
  busy: boolean;
  feedback: ImportFeedback;
  clearFeedback: () => void;
  setError: (value: string | null) => void;
  setMessage: (value: string | null) => void;
  setNextSteps: (value: string[]) => void;
  setHasQueuedJobs: (value: boolean) => void;
  submit: (task: () => Promise<boolean | void>) => Promise<void>;
}

const emptyFeedback: ImportFeedback = {
  message: null,
  nextSteps: [],
  hasQueuedJobs: false,
  error: null,
};

export function useImportRequest(onImported: () => void): ImportRequestState {
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<ImportFeedback>(emptyFeedback);
  const clearFeedback = useCallback(() => setFeedback(emptyFeedback), []);
  const setError = useCallback((error: string | null) => {
    setFeedback((current) => ({ ...current, error }));
  }, []);
  const setMessage = useCallback((message: string | null) => {
    setFeedback((current) => ({ ...current, message }));
  }, []);
  const setNextSteps = useCallback((nextSteps: string[]) => {
    setFeedback((current) => ({ ...current, nextSteps }));
  }, []);
  const setHasQueuedJobs = useCallback((hasQueuedJobs: boolean) => {
    setFeedback((current) => ({ ...current, hasQueuedJobs }));
  }, []);

  const submit = useCallback(async (task: () => Promise<boolean | void>) => {
    setBusy(true);
    clearFeedback();
    try {
      const imported = await task();
      if (imported !== false) onImported();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "导入失败，请重试");
    } finally {
      setBusy(false);
    }
  }, [clearFeedback, onImported, setError]);

  return {
    busy,
    feedback,
    clearFeedback,
    setError,
    setMessage,
    setNextSteps,
    setHasQueuedJobs,
    submit,
  };
}
