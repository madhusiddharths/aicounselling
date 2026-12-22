'use client';

import React, { useEffect, useRef, useState } from 'react';

type Props = {
  userId: string;
  uploadUrl?: string;
  size?: number;
};

const VoiceCircle: React.FC<Props> = ({
  userId,
  uploadUrl = '/api/audio',
  size = 128,
}) => {
  const [isListening, setIsListening] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  const start = async () => {
    if (recorderRef.current) return;
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          sampleRate: 44100,
        },
      });
      streamRef.current = stream;

      const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : (MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '');

      const mr = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);

      chunksRef.current = [];
      mr.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksRef.current.push(ev.data);
        }
      };

      recorderRef.current = mr;
      mr.start(); // collect all in one go until stopped
      setIsListening(true);
    } catch (e) {
      console.error('mic error', e);
      setError('Microphone permission required');
    }
  };

  const stopRecording = (): Promise<Blob | null> => {
    return new Promise((resolve) => {
      if (!recorderRef.current || recorderRef.current.state === 'inactive') {
        resolve(null);
        return;
      }
      recorderRef.current.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: recorderRef.current!.mimeType || 'audio/webm' });
        chunksRef.current = [];
        resolve(blob);
      };
      recorderRef.current.stop();
      setIsListening(false);
    });
  };

  const audioContextUnlocked = useRef(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    const audio = new Audio();
    audioRef.current = audio;
    return () => {
      if (recorderRef.current && recorderRef.current.state !== 'inactive') recorderRef.current.stop();
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const processVoice = async () => {
    try {
      const FASTAPI_BASE_URL = process.env.NEXT_PUBLIC_FASTAPI_BASE_URL || 'http://localhost:8000';
      const res = await fetch(`${FASTAPI_BASE_URL}/process_speech?userid=${encodeURIComponent(userId)}`);

      if (res.ok) {
        const data = await res.json();

        if (data.audio_base64 && audioRef.current) {
          audioRef.current.src = `data:audio/mp3;base64,${data.audio_base64}`;
          try {
            await audioRef.current.play();
          } catch (e) {
            console.error("Audio play error", e);
            setError("Audio playback blocked by browser.");
          }
        }
      } else {
        setError(`Backend Error: ${res.statusText}`);
      }
    } catch (e) {
      console.error('Processing error', e);
      setError("Failed to reach server for processing.");
    }
  };

  const onClick = async () => {
    if (!audioContextUnlocked.current && audioRef.current) {
      audioRef.current.src = "data:audio/mp3;base64,SUQzBAAAAAAAI1RTU0UAAAAPAAADTGF2ZjYxLjEuMTAwAAAAAAAAAAAAAAD/+0DAAAAAAAAAAAAAAAAAAAAAAABqb2luZWQAR0A=";
      audioRef.current.play().catch(() => { });
      audioContextUnlocked.current = true;
    }

    if (!isListening) {
      start();
    } else {
      setIsProcessing(true);
      const blob = await stopRecording();

      if (blob && blob.size > 0) {
        try {
          const form = new FormData();
          form.append('file', new File([blob], `audio_complete.webm`, { type: blob.type }));
          form.append('userId', userId);
          form.append('timestamp', String(Date.now()));
          form.append('frameId', "0");

          const res = await fetch(uploadUrl, { method: 'POST', body: form });
          if (!res.ok) console.error('Upload failed', res.status);
        } catch (e) {
          console.error(e);
        }
        await processVoice();
      }

      setIsProcessing(false);

      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
      recorderRef.current = null;
    }
  };

  return (
    <div className="flex w-full flex-col items-center justify-center gap-6">
      <button
        type="button"
        onClick={onClick}
        disabled={isProcessing}
        aria-label={isListening ? 'Stop and send' : 'Start speaking'}
        style={{ width: size, height: size }}
        className={`flex items-center justify-center rounded-full border-2 transition-colors disabled:cursor-wait disabled:border-line-2 disabled:bg-panel-2 disabled:text-faint ${
          isListening
            ? 'border-signal bg-raised text-signal'
            : 'border-signal bg-signal text-canvas hover:border-signal-hi hover:bg-signal-hi'
        }`}
      >
        {isListening ? (
          <svg className="h-9 w-9" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <rect x="5" y="5" width="14" height="14" rx="1" />
          </svg>
        ) : (
          <svg className="h-10 w-10" fill="none" viewBox="0 0 24 24" stroke="currentColor" aria-hidden="true">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.75} d="M19 11a7 7 0 01-7 7m0 0a7 7 0 01-7-7m7 7v4m0 0H8m4 0h4m-4-8a3 3 0 01-3-3V5a3 3 0 116 0v6a3 3 0 01-3 3z" />
          </svg>
        )}
      </button>

      <p role="status" className={`font-mono text-[13px] ${isListening ? 'text-ink-hi' : 'text-muted'}`}>
        {isProcessing ? 'Processing speech…' : isListening ? 'Listening. Tap to stop.' : 'Tap to speak'}
      </p>

      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
    </div>
  );
};

export default VoiceCircle;
