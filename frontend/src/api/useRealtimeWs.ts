import { useEffect, useRef, useState } from 'react';
import type { WsEvent } from '../types';

export function useRealtimeWs(onEvent: (event: WsEvent) => void) {
  const [connected, setConnected] = useState(false);
  const callbackRef = useRef(onEvent);
  callbackRef.current = onEvent;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retryTimer: number | undefined;
    let unmounted = false;

    const connect = () => {
      if (unmounted) return;
      const wsBase = (import.meta.env.VITE_WS_BASE || '').replace(/\/$/, '');
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      ws = new WebSocket(wsBase ? `${wsBase}/ws` : `${protocol}//${window.location.host}/ws`);

      ws.onopen = () => {
        if (!unmounted) setConnected(true);
      };

      ws.onmessage = (ev) => {
        try {
          const parsed = JSON.parse(ev.data) as WsEvent;
          callbackRef.current(parsed);
        } catch {
          // ignore malformed payload
        }
      };

      ws.onclose = () => {
        if (!unmounted) {
          setConnected(false);
          retryTimer = window.setTimeout(connect, 2500);
        }
      };

      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();

    return () => {
      unmounted = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      ws?.close();
    };
  }, []);

  return { wsConnected: connected };
}
