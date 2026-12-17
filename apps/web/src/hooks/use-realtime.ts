import { useSyncExternalStore } from "react";
import { getLiveEvents, getLiveStatus, subscribeToLive, type LiveEvent, type LiveStatus } from "@/lib/realtime";

export const useLiveStatus = (): LiveStatus => useSyncExternalStore(subscribeToLive, getLiveStatus, () => "connecting");
export const useLiveEvents = (): LiveEvent[] => useSyncExternalStore(subscribeToLive, getLiveEvents, () => []);