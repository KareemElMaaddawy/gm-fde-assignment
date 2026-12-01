import {
  BarVisualizer,
  LiveKitRoom,
  RoomAudioRenderer,
  StartAudio,
  useLocalParticipant,
  useVoiceAssistant,
} from "@livekit/components-react";
import { DisconnectReason } from "livekit-client";
import { useCallback, useEffect, useMemo, useRef } from "react";
import type { Ticket } from "./api";
import { answered, firstOnly, stateLabel } from "./view";

const ANSWER_MS = 15_000;
const OPTIONS = { audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true } };

export type Failure = { name: string; message: string };

type Props = {
  ticket: Ticket;
  onHangUp: () => void;
  // Ends the call. Both callbacks must be stable: the room reconnects when they change.
  onFailure: (failure: Failure) => void;
};

export function Call({ ticket, onHangUp, onFailure }: Props) {
  const connected = useRef(false);
  // Stable, as `onFailure` is: the room reconnects when `onError` changes.
  const { report, close } = useMemo(() => firstOnly(onFailure), [onFailure]);
  useEffect(() => close, [close]);
  const onConnected = useCallback(() => {
    connected.current = true;
  }, []);
  const onDisconnected = useCallback(
    (reason?: DisconnectReason) => {
      // The agent deletes the room to hang up.
      if (reason === DisconnectReason.ROOM_DELETED) onHangUp();
      // A failed connection is reported by `onError`, with its cause.
      else if (connected.current) report({ name: "LostError", message: "" });
    },
    [onHangUp, report],
  );

  return (
    <LiveKitRoom
      className="room"
      serverUrl={ticket.url}
      token={ticket.token}
      audio
      options={OPTIONS}
      onConnected={onConnected}
      onDisconnected={onDisconnected}
      onError={report}
    >
      <RoomAudioRenderer />
      <Controls onHangUp={onHangUp} onFailure={report} />
      <StartAudio label="Turn the sound on" />
    </LiveKitRoom>
  );
}

function Controls({ onHangUp, onFailure }: Omit<Props, "ticket">) {
  const { state, audioTrack } = useVoiceAssistant();
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  const here = answered(state);

  useEffect(() => {
    if (here) return;
    const timer = setTimeout(() => onFailure({ name: "NobodyError", message: "" }), ANSWER_MS);
    return () => clearTimeout(timer);
  }, [here, onFailure]);

  const toggle = () => {
    localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled).catch(onFailure);
  };

  return (
    <>
      <div className="state">
        <BarVisualizer state={state} track={audioTrack} barCount={5} />
        <p role="status" data-state={state}>
          {stateLabel(state)}
        </p>
      </div>
      <div className="buttons">
        <button type="button" onClick={toggle} disabled={!here}>
          {isMicrophoneEnabled || !here ? "Mute" : "Unmute"}
        </button>
        <button type="button" className="hang-up" onClick={onHangUp}>
          Hang up
        </button>
      </div>
    </>
  );
}
