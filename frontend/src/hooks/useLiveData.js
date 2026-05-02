import { useEffect, useRef, useState } from "react";
import { createWebSocket } from "../utils/api";

export function useLiveData() {
  const [liveData, setLiveData] = useState(null);
  const [connected, setConnected] = useState(false);
  const wsRef = useRef(null);

  useEffect(() => {
    const ws = createWebSocket(
      (msg) => {
        setConnected(true);
        setLiveData(msg);
      },
      () => setConnected(false)
    );
    wsRef.current = ws;

    return () => {
      if (wsRef.current) wsRef.current.close();
    };
  }, []);

  return { liveData, connected };
}
