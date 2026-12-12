import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { DebugPreview, HistoryTransport, SavedTurn } from '../../../shared/contracts/investigation-contracts';

interface Claim {
  turnId: string;
  key: string;
}

interface DebugScope {
  enabled?: boolean;
  debugVisible?: boolean;
  debugAnchor?: SavedTurn;
}

/** Hold one capability and one preview for the exact initiating workspace generation. */
export function useDebugTrace(
  history: HistoryTransport | undefined,
  investigation: string | undefined,
  host: string,
  scope: DebugScope | undefined,
) {
  const visible = scope?.debugVisible !== false && scope?.enabled !== false;
  const anchor = scope?.debugAnchor?.id;
  const [capable, setCapable] = useState<HistoryTransport>();
  const [preview, setPreview] = useState<{ epoch: number; value: DebugPreview }>();
  const pending = useRef<Claim | undefined>(undefined);
  const read = useRef<AbortController | undefined>(undefined);
  const generation = useRef(0);

  useEffect(() => {
    if (!history) return;
    const controller = new AbortController();
    void history
      .modelDebugAvailable(controller.signal)
      .then((available) => {
        if (available && !controller.signal.aborted) setCapable(history);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [history]);

  /** Drop the key and stop the optional read independently of diagnosis observation. */
  const invalidate = useCallback(() => {
    pending.current = undefined;
    read.current?.abort();
    read.current = undefined;
    return ++generation.current;
  }, []);

  useLayoutEffect(
    () => () => {
      const current = invalidate();
      queueMicrotask(() => setPreview((last) => (last && last.epoch < current ? undefined : last)));
    },
    [history, investigation, host, visible, anchor, invalidate],
  );

  /** Start a submission without carrying its predecessor's preview into it. */
  const reset = useCallback(() => {
    setPreview(undefined);
    return invalidate();
  }, [invalidate]);

  /** Keep a key only if the reply still belongs to the originating submission and visible context. */
  const hold = useCallback((epoch: number, turnId: string, key: string) => {
    if (epoch === generation.current) pending.current = { turnId, key };
  }, []);

  /** Claim on the first authoritative terminal read, even when streaming has already detached. */
  const claim = useCallback(
    (snapshot: SavedTurn) => {
      const owner = pending.current;
      if (!history || !owner || owner.turnId !== snapshot.id || snapshot.state === 'running') return;
      pending.current = undefined;
      if (snapshot.state === 'interrupted') return;
      const controller = new AbortController();
      const epoch = generation.current;
      read.current = controller;
      void history
        .consumeDebugTrace(owner.turnId, owner.key, controller.signal)
        .then((value) => {
          if (!controller.signal.aborted && generation.current === epoch && value.turn_id === owner.turnId)
            setPreview({ epoch, value });
        })
        .catch(() => undefined);
    },
    [history],
  );

  return {
    available: Boolean(history && history === capable),
    preview: visible ? preview?.value : undefined,
    reset,
    hold,
    claim,
  };
}
