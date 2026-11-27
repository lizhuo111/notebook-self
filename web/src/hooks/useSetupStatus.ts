import { useCallback, useEffect, useState } from "react";

import { apiClient } from "../api/client";
import type { SetupStatus } from "../api/types";

export function useSetupStatus() {
  const [setup, setSetup] = useState<SetupStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    apiClient.getSetup()
      .then((result) => {
        if (active) {
          setSetup(result);
          setError(null);
        }
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "运行环境读取失败");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [revision]);

  return { setup, loading, error, reload };
}
