import { useEffect, useRef, useState } from "react";
import { createWebSocket } from "../utils/api";

export function useLiveData() {
  const [liveData, setLiveData] = useState(null);
  const [connected, setConnected] = useState(false);
  const ctrlRef = useRef(null);

  useEffect(() => {
    const ctrl = createWebSocket(
      (msg) => {
        setConnected(true);
        setLiveData(msg);
      },
      () => setConnected(false),
    );
    ctrlRef.current = ctrl;

    return () => {
      // Calling close() sets the internal `closed` flag so no reconnect fires
      // after the component is gone, preventing state-update-on-unmounted errors.
      ctrlRef.current?.close();
    };
  }, []);

  return { liveData, connected };
}
