// The Jaeger UI base URL from /ops/summary (null unless `make run-obs`), fetched once per page load.
import { useEffect, useState } from "react";
import { api } from "../api/client";

let jaeger: Promise<string | null> | null = null;

export function useJaegerUrl(): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    jaeger ??= api.GET("/ops/summary").then(({ data }) => data?.jaeger_url ?? null);
    jaeger.then(setUrl);
  }, []);
  return url;
}
