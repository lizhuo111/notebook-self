export interface AppEventMap {
  unauthorized: { message: string };
  "brief-invalidated": { contentId?: string };
  "jobs-settled": { completedCount: number };
}

type Listener<K extends keyof AppEventMap> = (payload: AppEventMap[K]) => void;

const listeners: { [K in keyof AppEventMap]: Set<Listener<K>> } = {
  unauthorized: new Set(),
  "brief-invalidated": new Set(),
  "jobs-settled": new Set(),
};

export const appEvents = {
  emit<K extends keyof AppEventMap>(type: K, payload: AppEventMap[K]): void {
    for (const listener of Array.from(listeners[type])) {
      listener(payload);
    }
  },
  on<K extends keyof AppEventMap>(type: K, listener: Listener<K>): () => void {
    listeners[type].add(listener);
    return () => {
      listeners[type].delete(listener);
    };
  },
};
