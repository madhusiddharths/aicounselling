'use client';

import React, { useEffect, useRef, useState } from 'react';
import type * as FaceApi from '@vladmandic/face-api';

type Props = {
    userId: string;
};

// face-api is dynamically imported (browser-only) so it never runs during SSR.
// Models live in /public/models and are served statically. Load once per page.
let faceapi: typeof FaceApi | null = null;
let faceModelsLoaded = false;
async function loadFaceModels(): Promise<typeof FaceApi> {
    if (!faceapi) {
        faceapi = await import('@vladmandic/face-api');
    }
    if (!faceModelsLoaded) {
        await Promise.all([
            faceapi.nets.tinyFaceDetector.loadFromUri('/models'),
            faceapi.nets.faceExpressionNet.loadFromUri('/models'),
        ]);
        faceModelsLoaded = true;
    }
    return faceapi;
}

function pickAudioMime(): string {
    const prefs = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus'];
    for (const m of prefs) {
        if ((window as typeof window & { MediaRecorder: typeof MediaRecorder }).MediaRecorder?.isTypeSupported?.(m)) {
            return m;
        }
    }
    return 'audio/webm';
}

export default function LiveSession({ userId }: Props) {
    const videoRef = useRef<HTMLVideoElement>(null);
    const streamRef = useRef<MediaStream | null>(null);
    const [isSessionActive, setIsSessionActive] = useState(false);
    const [status, setStatus] = useState("Idle");
    const [reply, setReply] = useState<string>("");
    const [liveEmotion, setLiveEmotion] = useState<string>("");
    const emotionsRef = useRef<string[]>([]);

    // Audio-only recorder (we keep the video stream for preview + in-browser
    // emotion detection, but only upload audio to the backend).
    const mediaRecorderRef = useRef<MediaRecorder | null>(null);
    const audioChunksRef = useRef<Blob[]>([]);
    const faceLoopRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    const startSession = async () => {
        try {
            setStatus("Initializing...");
            setReply("");
            setLiveEmotion("");

            // Kick off model load + camera in parallel.
            const [stream, fa] = await Promise.all([
                navigator.mediaDevices.getUserMedia({ video: true, audio: true }),
                loadFaceModels(),
            ]);
            streamRef.current = stream;
            if (videoRef.current) {
                videoRef.current.srcObject = stream;
                await videoRef.current.play();
            }

            emotionsRef.current = [];
            setIsSessionActive(true);
            setStatus("Listening & Watching...");

            // 1. In-browser face-emotion loop (no backend round-trips).
            startVideoLoop(fa);

            // 2. Record AUDIO ONLY — the backend only needs audio for transcript + tone.
            const audioStream = new MediaStream(stream.getAudioTracks());
            const mime = pickAudioMime();
            const mr = new MediaRecorder(audioStream, { mimeType: mime });
            mediaRecorderRef.current = mr;

            audioChunksRef.current = [];
            mr.ondataavailable = (ev) => {
                if (ev.data.size > 0) audioChunksRef.current.push(ev.data);
            };
            mr.start();

        } catch (e) {
            console.error("Session start error", e);
            alert("Microphone/Camera permission required.");
        }
    };

    const stopRecording = (): Promise<Blob | null> => {
        return new Promise((resolve) => {
            if (!mediaRecorderRef.current || mediaRecorderRef.current.state === 'inactive') {
                resolve(null);
                return;
            }
            mediaRecorderRef.current.onstop = () => {
                const blob = new Blob(audioChunksRef.current, { type: 'audio/webm' });
                audioChunksRef.current = [];
                resolve(blob);
            };
            mediaRecorderRef.current.stop();
        });
    };

    const stopSession = async () => {
        setStatus("Processing final response...");
        setIsSessionActive(false);

        // Stop the face loop and media preview.
        if (faceLoopRef.current) {
            clearTimeout(faceLoopRef.current);
            faceLoopRef.current = null;
        }
        if (videoRef.current) videoRef.current.srcObject = null;

        const blob = await stopRecording();

        if (streamRef.current) {
            streamRef.current.getTracks().forEach(t => t.stop());
            streamRef.current = null;
        }

        if (!blob || blob.size === 0) {
            setStatus("Idle");
            return;
        }

        try {
            const formData = new FormData();
            // Audio-only blob — kept as .webm so the backend's splitext + ffmpeg/pydub path works.
            formData.append('file', new File([blob], `session.webm`, { type: blob.type }));
            formData.append('client_emotions', JSON.stringify(emotionsRef.current));

            const FASTAPI_BASE_URL = process.env.NEXT_PUBLIC_FASTAPI_BASE_URL || 'http://localhost:8000';
            const res = await fetch(`${FASTAPI_BASE_URL}/detect_video_emotions?user_id=${encodeURIComponent(userId)}`, {
                method: "POST",
                body: formData
            });

            if (res.ok) {
                const data = await res.json();
                console.log("Video Response:", data);
                setReply(data.final_response || "");
                setStatus("Replying...");

                if (data.audio_base64) {
                    const audio = new Audio(`data:audio/mp3;base64,${data.audio_base64}`);
                    audio.play();
                    audio.onended = () => setStatus("Idle");
                } else {
                    setStatus("Idle");
                }
            } else {
                setStatus("Error processing response.");
            }
        } catch (e) {
            console.error(e);
            setStatus("Error connecting to backend.");
        }
    };

    // --- In-browser emotion detection (replaces per-second /analyze_frame calls) ---
    const startVideoLoop = (fa: typeof FaceApi) => {
        const options = new fa.TinyFaceDetectorOptions();

        const loop = async () => {
            const video = videoRef.current;
            if (!streamRef.current?.active || !video || video.readyState < 2) {
                if (streamRef.current?.active) {
                    faceLoopRef.current = setTimeout(loop, 1000);
                }
                return;
            }

            try {
                const result = await fa
                    .detectSingleFace(video, options)
                    .withFaceExpressions();

                if (result?.expressions) {
                    const top = result.expressions.asSortedArray()[0];
                    if (top && top.probability > 0.3) {
                        emotionsRef.current.push(top.expression);
                        setLiveEmotion(top.expression);
                    }
                }
            } catch (e) {
                console.warn("Face detection error", e);
            }

            if (streamRef.current?.active) {
                faceLoopRef.current = setTimeout(loop, 1000); // ~1 FPS
            }
        };
        loop();
    };

    // Cleanup on unmount.
    useEffect(() => {
        return () => {
            if (faceLoopRef.current) clearTimeout(faceLoopRef.current);
            if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
                try { mediaRecorderRef.current.stop(); } catch { /* ignore */ }
            }
            if (streamRef.current) {
                streamRef.current.getTracks().forEach(t => t.stop());
                streamRef.current = null;
            }
        };
    }, []);

    return (
        // Width follows viewport height so the 16:9 preview and its button fit the pane without scrolling.
        <div className="flex w-full max-w-[clamp(18rem,calc((100dvh-32rem)*16/9),42rem)] flex-col items-center gap-5">
            <div className="relative aspect-video w-full overflow-hidden rounded-ui border border-line-2 bg-canvas">
                <video
                    ref={videoRef}
                    muted
                    playsInline
                    className="h-full w-full scale-x-[-1] object-cover" // mirror effect
                />

                {!isSessionActive && (
                    <p className="absolute inset-0 flex items-center justify-center px-6 text-center text-sm text-muted">
                        Your camera preview appears here. Video stays in your browser; only the audio and the expression labels are sent.
                    </p>
                )}

                {/* Status Overlay */}
                <div role="status" className="absolute left-3 top-3 flex items-center gap-2 rounded-ui border border-line-2 bg-canvas/90 px-2.5 py-1 font-mono text-xs text-ink">
                    <span aria-hidden="true" className={`h-1.5 w-1.5 ${isSessionActive ? 'bg-signal' : 'bg-faint'}`} />
                    {status}
                </div>

                {liveEmotion && isSessionActive && (
                    <div className="absolute right-3 top-3 rounded-ui border border-line-2 bg-canvas/90 px-2.5 py-1 font-mono text-xs text-ink">
                        {liveEmotion}
                    </div>
                )}
            </div>

            {reply && !isSessionActive && (
                <div className="w-full whitespace-pre-wrap border-l-2 border-signal pl-4 text-base leading-relaxed text-ink">
                    {reply}
                </div>
            )}

            {!isSessionActive ? (
                <button type="button" onClick={startSession} className="btn btn-primary">
                    Start live session
                </button>
            ) : (
                <button type="button" onClick={stopSession} className="btn btn-line">
                    <span aria-hidden="true" className="h-2.5 w-2.5 bg-signal" />
                    End and get response
                </button>
            )}
        </div>
    );
}
