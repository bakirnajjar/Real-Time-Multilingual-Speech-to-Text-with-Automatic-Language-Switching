#!/usr/bin/env python3
"""
Continuous Language Identification (LID) with Speech-to-Text (STT) Switching.

This module provides real-time multilingual speech-to-text transcription with
automatic language switching between English and Arabic. It uses Azure Cognitive
Services Speech containers for on-premises processing with low latency.

Architecture Overview:
    ┌─────────────────┐
    │   Microphone    │
    └────────┬────────┘
             │ Audio Stream (16kHz, 16-bit, mono)
             │
             ├───────────────────────────────────┐
             │                                   │
             ▼                                   ▼
    ┌─────────────────┐               ┌─────────────────┐
    │  LID Container  │               │  Delay Buffer   │
    │   (Immediate)   │               │   (700ms)       │
    └────────┬────────┘               └────────┬────────┘
             │                                   │
             │ Language Events                   │
             │ (en-US / ar-AE)                  │
             │                                   │
             ▼                                   ▼
    ┌─────────────────────────────────────────────────────┐
    │              Language Switch Manager                 │
    │  ┌─────────────┐    Switch    ┌─────────────┐      │
    │  │ EN-US STT   │◄────────────►│ AR-AE STT   │      │
    │  │ Container   │              │ Container   │      │
    │  └─────────────┘              └─────────────┘      │
    └─────────────────────────────────────────────────────┘
                            │
                            ▼
                  ┌─────────────────┐
                  │  Transcription  │
                  │     Output      │
                  └─────────────────┘

Key Features:
    - Continuous language identification during speech
    - Automatic STT container switching based on detected language
    - Configurable delay buffer to allow LID to label audio before STT
    - Overlap injection to prevent word loss at language boundaries
    - Real-time partial and final transcription output

Usage:
    python continuous_lid_switch_stt.py [options]
    
    See --help for available configuration options.

Requirements:
    - Python 3.10+
    - Azure Cognitive Services Speech SDK
    - sounddevice for audio capture
    - Running Docker containers for LID and STT services

Author: Bakir Najjar
License: MIT
Repository: https://github.com/yourusername/multilingual-stt
"""

from __future__ import annotations

import argparse
import collections
import logging
import queue
import signal
import sys
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

import sounddevice as sd
import azure.cognitiveservices.speech as speechsdk

if TYPE_CHECKING:
    pass

# =============================================================================
# Constants
# =============================================================================

# Azure Speech SDK uses 100-nanosecond (HNS) units for timing
# This is a common unit in Windows and .NET for high-precision timing
HNS_PER_SEC: int = 10_000_000  # 100-nanosecond units per second (10^7)
HNS_PER_MS: int = HNS_PER_SEC // 1000  # 100-nanosecond units per millisecond

# -----------------------------------------------------------------------------
# Language Configuration
# -----------------------------------------------------------------------------
# BCP-47 language tags for supported languages
# Add more languages here to extend support (also update _is_valid_switch)
LANG_ENGLISH = "en-US"  # English - United States
LANG_ARABIC = "ar-AE"   # Arabic - United Arab Emirates
DEFAULT_LANGUAGE = LANG_ENGLISH  # Initial language before first LID detection

# -----------------------------------------------------------------------------
# Timing Configuration (all values in milliseconds unless noted)
# -----------------------------------------------------------------------------
DEFAULT_SAMPLE_RATE = 16000  # Audio sample rate in Hz (16kHz is standard for speech)
DEFAULT_FRAME_MS = 20        # Microphone frame size (20ms = 320 samples at 16kHz)
DEFAULT_DELAY_MS = 700       # Delay before sending audio to STT (gives LID time to detect)
DEFAULT_OVERLAP_MS = 300     # Audio overlap injected when switching languages
DEFAULT_MIN_LID_MS = 300     # Minimum LID segment duration to be considered valid
DEFAULT_SWITCH_CONFIRMATIONS = 2  # Consecutive LID detections required before switching

# -----------------------------------------------------------------------------
# Container Port Configuration
# -----------------------------------------------------------------------------
# Default ports for Azure Cognitive Services containers (see docker-compose.yml)
DEFAULT_LID_PORT = 5002     # Language Identification container
DEFAULT_STT_EN_PORT = 5001  # English Speech-to-Text container
DEFAULT_STT_AR_PORT = 5000  # Arabic Speech-to-Text container


# =============================================================================
# Type Aliases
# =============================================================================

# AudioFrame: Timestamped audio data
#   - start_hns: Start timestamp in 100-nanosecond units
#   - end_hns: End timestamp in 100-nanosecond units  
#   - pcm_data: Raw PCM audio bytes (16-bit signed, little-endian)
AudioFrame = tuple[int, int, bytes]

# LidEvent: Language identification result
#   - language: Detected language code (e.g., "en-US", "ar-AE")
#   - start_hns: Start timestamp of the detected segment
#   - end_hns: End timestamp of the detected segment
LidEvent = tuple[str, int, int]


# =============================================================================
# Audio Format Configuration
# =============================================================================

@dataclass(frozen=True)
class AudioFormat:
    """
    Audio format specification for speech recognition.
    
    This class defines the audio parameters required by Azure Speech SDK
    and ensures consistency across microphone capture and STT processing.
    
    Attributes:
        sample_rate: Samples per second (Hz). Default 16000 for speech.
        channels: Number of audio channels. Must be 1 (mono) for Speech SDK.
        bits_per_sample: Bits per sample. Must be 16 for Speech SDK.
        frame_ms: Frame duration in milliseconds for microphone capture.
    
    Note:
        Azure Speech SDK requires 16kHz, 16-bit, mono PCM audio.
        Changing these values may cause recognition failures.
    """
    
    sample_rate: int = DEFAULT_SAMPLE_RATE
    channels: int = 1
    bits_per_sample: int = 16
    frame_ms: int = DEFAULT_FRAME_MS

    @property
    def frame_samples(self) -> int:
        """Number of samples per frame."""
        return self.sample_rate * self.frame_ms // 1000

    @property
    def bytes_per_sample(self) -> int:
        """Bytes per audio sample."""
        return self.bits_per_sample // 8

    @property
    def frame_bytes(self) -> int:
        """Total bytes per frame."""
        return self.frame_samples * self.channels * self.bytes_per_sample

    @property
    def hns_per_sample(self) -> int:
        """100-nanosecond units per sample."""
        return HNS_PER_SEC // self.sample_rate

    def create_stream_format(self) -> speechsdk.audio.AudioStreamFormat:
        """Create Azure Speech SDK audio stream format."""
        return speechsdk.audio.AudioStreamFormat(
            samples_per_second=self.sample_rate,
            bits_per_sample=self.bits_per_sample,
            channels=self.channels,
        )


# =============================================================================
# Microphone Capture
# =============================================================================

class MicrophoneStreamer:
    """
    Captures audio from the microphone and distributes it to LID and STT streams.
    
    This class implements dual-path audio streaming:
    1. **Immediate path**: Audio is sent directly to the LID container for
       real-time language detection with minimal latency.
    2. **Delayed path**: Audio is queued with timestamps for later delivery
       to the appropriate STT container based on LID results.
    
    The delayed path allows the system to "look ahead" and know which language
    is being spoken before the audio reaches STT, enabling seamless switching.
    
    Thread Safety:
        This class is thread-safe. The audio callback runs in a separate thread
        managed by sounddevice, and all shared state is protected by locks.
    
    Attributes:
        fmt: Audio format configuration.
        device: Optional sounddevice input device index.
        frames_queue: Queue of timestamped audio frames for STT.
    
    Example:
        >>> fmt = AudioFormat()
        >>> mic = MicrophoneStreamer(fmt)
        >>> mic.attach_lid_stream(lid_push_stream)
        >>> mic.start()
        >>> # ... audio capture is now running
        >>> mic.stop()
    """

    def __init__(self, fmt: AudioFormat, device: int | None = None):
        self.fmt = fmt
        self.device = device
        
        if fmt.sample_rate != DEFAULT_SAMPLE_RATE:
            raise ValueError(f"Expected {DEFAULT_SAMPLE_RATE}Hz sample rate.")

        # Timestamp tracking
        self._sample_count: int = 0
        self._sample_lock = threading.Lock()

        # Audio queues and streams
        self._frames_queue: queue.Queue[AudioFrame] = queue.Queue(maxsize=5000)
        self._lid_push_stream: speechsdk.audio.PushAudioInputStream | None = None
        
        # Control
        self._stop_event = threading.Event()
        self._stream: sd.RawInputStream | None = None

    def attach_lid_stream(self, stream: speechsdk.audio.PushAudioInputStream) -> None:
        """Attach LID push stream for immediate audio delivery."""
        self._lid_push_stream = stream

    @property
    def frames_queue(self) -> queue.Queue[AudioFrame]:
        """Queue of timestamped audio frames for STT."""
        return self._frames_queue

    def get_current_hns(self) -> int:
        """Get current microphone position in 100-nanosecond units."""
        with self._sample_lock:
            return self._sample_count * self.fmt.hns_per_sample

    def _audio_callback(self, indata, frames: int, time_info, status) -> None:
        """Callback invoked by sounddevice for each audio frame."""
        if self._stop_event.is_set():
            return
            
        if status:
            logging.warning("Microphone status: %s", status)

        pcm_data = bytes(indata)
        if len(pcm_data) != self.fmt.frame_bytes:
            return

        # Calculate frame timestamps
        with self._sample_lock:
            start_samples = self._sample_count
            self._sample_count += self.fmt.frame_samples
            end_samples = self._sample_count

        start_hns = start_samples * self.fmt.hns_per_sample
        end_hns = end_samples * self.fmt.hns_per_sample

        # Send to LID immediately (no delay)
        if self._lid_push_stream is not None:
            try:
                self._lid_push_stream.write(pcm_data)
            except Exception:
                pass

        # Queue for delayed STT delivery
        self._enqueue_frame(start_hns, end_hns, pcm_data)

    def _enqueue_frame(self, start_hns: int, end_hns: int, pcm_data: bytes) -> None:
        """Add frame to queue, dropping oldest if full."""
        try:
            self._frames_queue.put_nowait((start_hns, end_hns, pcm_data))
        except queue.Full:
            try:
                self._frames_queue.get_nowait()  # Drop oldest
                self._frames_queue.put_nowait((start_hns, end_hns, pcm_data))
            except Exception:
                pass

    def start(self) -> None:
        """Start microphone capture."""
        self._stop_event.clear()
        self._stream = sd.RawInputStream(
            samplerate=self.fmt.sample_rate,
            channels=self.fmt.channels,
            dtype="int16",
            blocksize=self.fmt.frame_samples,
            callback=self._audio_callback,
            device=self.device,
        )
        self._stream.start()
        logging.info("Microphone started")

    def stop(self) -> None:
        """Stop microphone capture and cleanup."""
        self._stop_event.set()
        
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

        if self._lid_push_stream is not None:
            try:
                self._lid_push_stream.close()
            except Exception:
                pass
            self._lid_push_stream = None
        
        logging.info("Microphone stopped")


# =============================================================================
# Language Switching STT Manager
# =============================================================================

@dataclass
class SwitchState:
    """
    Encapsulates language switch state for thread-safe access.
    
    This class tracks the current language, pending language switches,
    and confirmed switch triggers. It's used by SwitchingSttManager to
    coordinate between the LID processing thread and the STT delivery thread.
    
    State Machine:
        1. current_lang tracks the active STT language
        2. When a different language is detected, it accumulates in pending_*
        3. After switch_confirmations consecutive detections, switch_ready is set
        4. The STT thread executes the switch and clears the trigger
    
    Attributes:
        current_lang: Currently active language for STT.
        current_end_hns: Latest audio timestamp processed in current language.
        pending_lang: Language being considered for switch.
        pending_start_hns: Start timestamp of first pending detection.
        pending_end_hns: End timestamp of latest pending detection.
        pending_count: Number of consecutive pending detections.
        switch_ready: True when switch should be executed.
        switch_to_lang: Target language for the switch.
        switch_at_hns: Timestamp at which to execute the switch.
    """
    
    # Current active language state
    current_lang: str | None = None
    current_end_hns: int = 0
    
    # Pending switch accumulation (waiting for confirmation)
    pending_lang: str | None = None
    pending_start_hns: int = 0
    pending_end_hns: int = 0
    pending_count: int = 0
    
    # Confirmed switch trigger (ready to execute)
    switch_ready: bool = False
    switch_to_lang: str | None = None
    switch_at_hns: int = 0

    def reset_pending(self) -> None:
        """Reset pending switch state."""
        self.pending_lang = None
        self.pending_count = 0
        self.pending_start_hns = 0
        self.pending_end_hns = 0

    def clear_switch(self) -> None:
        """Clear the switch trigger."""
        self.switch_ready = False
        self.switch_to_lang = None
        self.switch_at_hns = 0


class SwitchingSttManager:
    """
    Manages STT recognizers with automatic language switching based on LID events.
    
    This is the core orchestration component that coordinates:
    1. Processing LID events to detect language changes
    2. Managing the active STT recognizer instance
    3. Executing seamless language switches with audio overlap
    
    Architecture:
        The manager runs two background threads:
        - LID Loop: Processes language detection events and updates switch state
        - STT Loop: Pushes audio frames and executes language switches
    
    Switch Logic:
        To prevent false switches from momentary language detection fluctuations,
        the manager requires multiple consecutive LID detections (configurable)
        before executing a switch. When switching:
        1. Audio is pushed up to the switch point to the current recognizer
        2. The current recognizer is stopped
        3. Overlap audio is injected into the new recognizer
        4. The new recognizer is started
    
    Thread Safety:
        State is protected by locks. The LID loop updates switch state,
        and the STT loop reads it and executes switches.
    
    Attributes:
        See __init__ for configuration parameters.
    
    Example:
        >>> manager = SwitchingSttManager(
        ...     stt_en_host="http://localhost:5001",
        ...     stt_ar_host="http://localhost:5000",
        ...     mic=microphone_streamer,
        ...     lid_events_queue=lid_queue,
        ... )
        >>> manager.start()
        >>> # ... recognition is now running
        >>> manager.stop()
    """

    def __init__(
        self,
        stt_en_host: str,
        stt_ar_host: str,
        mic: MicrophoneStreamer,
        lid_events_queue: queue.Queue[LidEvent],
        delay_ms: int = DEFAULT_DELAY_MS,
        overlap_ms: int = DEFAULT_OVERLAP_MS,
        min_lid_ms: int = DEFAULT_MIN_LID_MS,
        switch_confirmations: int = DEFAULT_SWITCH_CONFIRMATIONS,
        show_partials: bool = True,
    ):
        # Convert hosts to WebSocket format for Speech SDK
        self._stt_en_host = self._to_websocket_url(stt_en_host)
        self._stt_ar_host = self._to_websocket_url(stt_ar_host)
        
        self._mic = mic
        self._lid_events_queue = lid_events_queue
        self._show_partials = show_partials

        # Timing configuration (convert to HNS)
        self._delay_hns = delay_ms * HNS_PER_MS
        self._overlap_hns = overlap_ms * HNS_PER_MS
        self._min_lid_hns = min_lid_ms * HNS_PER_MS
        self._switch_confirmations = max(1, switch_confirmations)

        # Thread synchronization
        self._state_lock = threading.Lock()
        self._print_lock = threading.Lock()
        self._stop_event = threading.Event()

        # State management
        self._state = SwitchState()

        # Recent frames buffer for overlap injection
        self._recent_frames: collections.deque[AudioFrame] = collections.deque()
        self._recent_max_hns = self._overlap_hns + HNS_PER_SEC  # 1 second extra buffer

        # Pending frame for STT (held when budget exceeded)
        self._pending_frame: AudioFrame | None = None

        # Active recognizer
        self._active_recognizer: speechsdk.SpeechRecognizer | None = None
        self._active_push: speechsdk.audio.PushAudioInputStream | None = None
        self._active_tag: str | None = None

        # Background threads
        self._lid_thread = threading.Thread(target=self._lid_loop, daemon=True, name="LID-Loop")
        self._stt_thread = threading.Thread(target=self._stt_loop, daemon=True, name="STT-Loop")

    @staticmethod
    def _to_websocket_url(url: str) -> str:
        """Convert HTTP URL to WebSocket URL for Speech SDK."""
        url = url.rstrip("/")
        if url.startswith("http://"):
            return "ws://" + url[7:]
        if url.startswith("https://"):
            return "wss://" + url[8:]
        return url

    @staticmethod
    def _normalize_language(lang: str) -> str:
        """Normalize language code to standard format."""
        lang_lower = lang.lower()
        if lang_lower.startswith("en"):
            return LANG_ENGLISH
        if lang_lower.startswith("ar"):
            return LANG_ARABIC
        return lang

    def _create_recognizer(self, lang: str) -> tuple[speechsdk.SpeechRecognizer, speechsdk.audio.PushAudioInputStream, str]:
        """Create and configure an STT recognizer for the given language."""
        is_arabic = lang.lower().startswith("ar")
        host = self._stt_ar_host if is_arabic else self._stt_en_host
        recog_lang = LANG_ARABIC if is_arabic else LANG_ENGLISH
        tag = recog_lang

        # Configure speech recognition
        speech_config = speechsdk.SpeechConfig(host=host)
        speech_config.speech_recognition_language = recog_lang

        # Create audio stream
        stream_format = self._mic.fmt.create_stream_format()
        push_stream = speechsdk.audio.PushAudioInputStream(stream_format=stream_format)
        audio_config = speechsdk.audio.AudioConfig(stream=push_stream)

        # Create recognizer
        recognizer = speechsdk.SpeechRecognizer(
            speech_config=speech_config,
            audio_config=audio_config
        )

        # Connect event handlers
        self._connect_recognizer_events(recognizer, tag)

        return recognizer, push_stream, tag

    def _connect_recognizer_events(self, recognizer: speechsdk.SpeechRecognizer, tag: str) -> None:
        """Connect event handlers to the recognizer."""
        last_partial = {"text": ""}

        def on_recognizing(evt: speechsdk.SpeechRecognitionEventArgs) -> None:
            if not self._show_partials:
                return
            if evt.result.reason != speechsdk.ResultReason.RecognizingSpeech:
                return
            
            text = (evt.result.text or "").strip()
            if not text or text == last_partial["text"]:
                return
            
            last_partial["text"] = text
            display_text = text[:120] + ("…" if len(text) > 120 else "")
            
            with self._print_lock:
                sys.stdout.write(f"\r[{tag}] ~ {display_text}   ")
                sys.stdout.flush()

        def on_recognized(evt: speechsdk.SpeechRecognitionEventArgs) -> None:
            if evt.result.reason != speechsdk.ResultReason.RecognizedSpeech:
                return
            
            text = (evt.result.text or "").strip()
            if not text:
                return
            
            with self._print_lock:
                sys.stdout.write("\r" + " " * 150 + "\r")
                print(f"[{tag}] {text}")

        def on_canceled(evt: speechsdk.SpeechRecognitionCanceledEventArgs) -> None:
            logging.error("STT canceled (%s): %s", tag, evt.reason)
            if evt.reason == speechsdk.CancellationReason.Error:
                logging.error("STT error (%s): %s", tag, evt.error_details)

        recognizer.recognizing.connect(on_recognizing)
        recognizer.recognized.connect(on_recognized)
        recognizer.canceled.connect(on_canceled)

    def _start_recognizer(self, lang: str) -> None:
        """Start a new STT recognizer for the given language."""
        self._stop_recognizer()

        # Collect overlap audio before creating new recognizer
        overlap_data = b"".join(pcm for _, _, pcm in self._recent_frames)

        # Create and configure new recognizer
        self._active_recognizer, self._active_push, self._active_tag = self._create_recognizer(lang)

        # Inject overlap audio before starting (primes the buffer)
        if overlap_data:
            try:
                self._active_push.write(overlap_data)
            except Exception:
                pass

        # Start recognition
        self._active_recognizer.start_continuous_recognition()
        
        # Brief pause for recognizer initialization
        time.sleep(0.05)

        with self._print_lock:
            print(f"\n--- STT ACTIVE: {self._active_tag} ---")

    def _stop_recognizer(self) -> None:
        """Stop the current active recognizer."""
        if self._active_recognizer is None:
            return
        
        try:
            self._active_recognizer.stop_continuous_recognition()
        except Exception:
            pass
        
        try:
            if self._active_push:
                self._active_push.close()
        except Exception:
            pass
        
        self._active_recognizer = None
        self._active_push = None
        self._active_tag = None

    def _lid_loop(self) -> None:
        """Process LID events and determine language switches."""
        while not self._stop_event.is_set():
            # Get next LID event
            try:
                lang, start_hns, end_hns = self._lid_events_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            # Skip invalid or unknown languages
            if not lang or lang == "unknown":
                continue

            # Skip segments that are too short
            duration_hns = max(0, end_hns - start_hns)
            if duration_hns < self._min_lid_hns:
                continue

            # Normalize to standard language code
            normalized_lang = self._normalize_language(lang)

            with self._state_lock:
                self._process_lid_event(normalized_lang, start_hns, end_hns)

    def _process_lid_event(self, lang: str, start_hns: int, end_hns: int) -> None:
        """Process a single LID event (must be called with state_lock held)."""
        state = self._state

        # Initialize on first event
        if state.current_lang is None:
            state.current_lang = DEFAULT_LANGUAGE
            state.current_end_hns = max(state.current_end_hns, end_hns)
            return

        # Same language - extend end time and reset pending
        if lang == state.current_lang:
            state.current_end_hns = max(state.current_end_hns, end_hns)
            state.reset_pending()
            return

        # Validate language switch direction
        if not self._is_valid_switch(state.current_lang, lang):
            return

        # Accumulate confirmations
        if state.pending_lang == lang:
            state.pending_count += 1
            state.pending_end_hns = end_hns
        else:
            state.pending_lang = lang
            state.pending_start_hns = start_hns
            state.pending_end_hns = end_hns
            state.pending_count = 1

        # Check if switch should be triggered
        if state.pending_count >= self._switch_confirmations:
            state.switch_ready = True
            state.switch_to_lang = lang
            state.switch_at_hns = state.pending_start_hns
            state.reset_pending()

    @staticmethod
    def _is_valid_switch(current: str, target: str) -> bool:
        """Check if switching from current to target language is allowed."""
        if current == LANG_ARABIC:
            return target == LANG_ENGLISH
        if current == LANG_ENGLISH:
            return target == LANG_ARABIC
        return True

    def _stt_loop(self) -> None:
        """Main STT processing loop - pushes audio and handles switches."""
        stt_cursor_hns = 0

        # Initialize with default language
        with self._state_lock:
            if self._state.current_lang is None:
                self._state.current_lang = DEFAULT_LANGUAGE
        self._start_recognizer(DEFAULT_LANGUAGE)

        while not self._stop_event.is_set():
            # Calculate timing bounds
            mic_hns = self._mic.get_current_hns()
            max_delayed_hns = max(0, mic_hns - self._delay_hns)

            # Get current state snapshot
            with self._state_lock:
                current_end = self._state.current_end_hns
                do_switch = self._state.switch_ready
                switch_lang = self._state.switch_to_lang
                switch_at = self._state.switch_at_hns

            # Calculate audio budget
            budget = min(current_end, max_delayed_hns) if current_end > 0 else max_delayed_hns

            # Handle pending switch
            if do_switch and switch_lang and switch_at <= max_delayed_hns:
                stt_cursor_hns = self._execute_switch(switch_lang, switch_at, max_delayed_hns, stt_cursor_hns)
                continue

            # Normal audio push
            pushed = self._push_audio_to_budget(budget, stt_cursor_hns)
            if pushed > stt_cursor_hns:
                stt_cursor_hns = pushed
            else:
                time.sleep(0.01)

    def _execute_switch(self, switch_lang: str, switch_at: int, max_delayed: int, cursor: int) -> int:
        """Execute a language switch, pushing audio up to switch point first."""
        # Push audio up to switch point
        switch_budget = min(switch_at, max_delayed)
        cursor = self._push_audio_to_budget(switch_budget, cursor)

        # Update state
        with self._state_lock:
            self._state.current_lang = switch_lang
            self._state.current_end_hns = cursor
            self._state.clear_switch()

        # Start new recognizer
        self._start_recognizer(switch_lang)
        return cursor

    def _push_audio_to_budget(self, budget: int, cursor: int) -> int:
        """Push audio frames up to the given budget. Returns new cursor position."""
        while not self._stop_event.is_set():
            # Get next frame
            frame = self._get_next_frame()
            if frame is None:
                break

            start_hns, end_hns, pcm_data = frame

            # Check if frame exceeds budget
            if end_hns > budget:
                self._pending_frame = frame
                break

            # Add to recent frames buffer
            self._add_to_recent_frames(start_hns, end_hns, pcm_data)

            # Push to active recognizer
            if self._active_push is not None:
                try:
                    self._active_push.write(pcm_data)
                    cursor = end_hns
                except Exception:
                    pass

        return cursor

    def _get_next_frame(self) -> AudioFrame | None:
        """Get the next audio frame from pending or queue."""
        if self._pending_frame is not None:
            frame = self._pending_frame
            self._pending_frame = None
            return frame
        
        try:
            return self._mic.frames_queue.get_nowait()
        except queue.Empty:
            return None

    def _add_to_recent_frames(self, start_hns: int, end_hns: int, pcm_data: bytes) -> None:
        """Add frame to recent buffer, trimming old frames."""
        self._recent_frames.append((start_hns, end_hns, pcm_data))
        
        # Trim old frames
        while self._recent_frames and (end_hns - self._recent_frames[0][0]) > self._recent_max_hns:
            self._recent_frames.popleft()

    def start(self) -> None:
        """Start the STT manager threads."""
        self._stop_event.clear()
        self._lid_thread.start()
        self._stt_thread.start()
        logging.info("STT manager started")

    def stop(self) -> None:
        """Stop the STT manager and cleanup."""
        self._stop_event.set()
        self._stop_recognizer()
        
        # Wait for threads to finish
        for thread in (self._lid_thread, self._stt_thread):
            try:
                thread.join(timeout=2)
            except Exception:
                pass
        
        logging.info("STT manager stopped")


# =============================================================================
# LID Recognizer Setup
# =============================================================================

def create_lid_recognizer(
    host: str,
    audio_format: AudioFormat,
    candidates: list[str],
) -> tuple[speechsdk.SourceLanguageRecognizer, speechsdk.audio.PushAudioInputStream]:
    """Create and configure a Language Identification recognizer."""
    # Ensure WebSocket format for LID
    host = host.rstrip("/")
    if host.startswith("http://"):
        host = "ws://" + host[7:]
    if host.startswith("https://"):
        host = "wss://" + host[8:]

    # Create audio input stream
    stream_format = audio_format.create_stream_format()
    push_stream = speechsdk.audio.PushAudioInputStream(stream_format=stream_format)
    audio_config = speechsdk.audio.AudioConfig(stream=push_stream)

    # Configure LID
    speech_config = speechsdk.SpeechConfig(host=host)
    speech_config.set_property(
        speechsdk.PropertyId.SpeechServiceConnection_LanguageIdMode,
        "Continuous",
    )

    auto_detect_config = speechsdk.languageconfig.AutoDetectSourceLanguageConfig(
        languages=candidates
    )

    recognizer = speechsdk.SourceLanguageRecognizer(
        speech_config=speech_config,
        auto_detect_source_language_config=auto_detect_config,
        audio_config=audio_config,
    )

    return recognizer, push_stream


def connect_lid_events(
    recognizer: speechsdk.SourceLanguageRecognizer,
    events_queue: queue.Queue[LidEvent],
) -> None:
    """Connect event handlers to LID recognizer."""
    
    def on_recognized(evt: speechsdk.SpeechRecognitionEventArgs) -> None:
        if evt.result.reason != speechsdk.ResultReason.RecognizedSpeech:
            return
        
        try:
            lang = speechsdk.AutoDetectSourceLanguageResult(evt.result).language or "unknown"
        except Exception:
            lang = "unknown"
        
        start_hns = int(getattr(evt.result, "offset", 0) or 0)
        duration_hns = int(getattr(evt.result, "duration", 0) or 0)
        end_hns = start_hns + duration_hns if duration_hns > 0 else start_hns
        
        events_queue.put((lang, start_hns, end_hns))

    def on_canceled(evt: speechsdk.SpeechRecognitionCanceledEventArgs) -> None:
        logging.error("LID canceled: %s", evt.reason)
        if evt.reason == speechsdk.CancellationReason.Error:
            logging.error("LID error: %s", evt.error_details)

    recognizer.recognized.connect(on_recognized)
    recognizer.canceled.connect(on_canceled)


# =============================================================================
# Argument Parsing
# =============================================================================

def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Continuous LID with automatic EN/AR STT container switching",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    # Container hosts
    parser.add_argument(
        "--lid",
        default=f"http://localhost:{DEFAULT_LID_PORT}",
        help="LID container host URL",
    )
    parser.add_argument(
        "--stt-en",
        default=f"http://localhost:{DEFAULT_STT_EN_PORT}",
        help="English STT container host URL",
    )
    parser.add_argument(
        "--stt-ar",
        default=f"http://localhost:{DEFAULT_STT_AR_PORT}",
        help="Arabic STT container host URL",
    )

    # LID configuration
    parser.add_argument(
        "--candidates",
        default=f"{LANG_ENGLISH},{LANG_ARABIC}",
        help="Comma-separated LID candidate locales",
    )

    # Timing configuration
    parser.add_argument(
        "--delay-ms",
        type=int,
        default=DEFAULT_DELAY_MS,
        help="STT delay buffer (gives LID time to label audio)",
    )
    parser.add_argument(
        "--overlap-ms",
        type=int,
        default=DEFAULT_OVERLAP_MS,
        help="Overlap audio injected after switching",
    )
    parser.add_argument(
        "--min-lid-ms",
        type=int,
        default=DEFAULT_MIN_LID_MS,
        help="Ignore LID segments shorter than this",
    )
    parser.add_argument(
        "--switch-confirmations",
        type=int,
        default=DEFAULT_SWITCH_CONFIRMATIONS,
        help="Required consecutive LID segments before switching",
    )

    # Audio configuration
    parser.add_argument(
        "--frame-ms",
        type=int,
        default=DEFAULT_FRAME_MS,
        help="Microphone frame size in milliseconds",
    )
    parser.add_argument(
        "--device",
        type=int,
        default=None,
        help="Sounddevice input device index",
    )
    parser.add_argument(
        "--rate",
        type=int,
        default=DEFAULT_SAMPLE_RATE,
        help="Audio sample rate in Hz",
    )

    # Output options
    parser.add_argument(
        "--no-partials",
        action="store_true",
        help="Disable partial transcription output",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging",
    )

    return parser.parse_args()


def validate_candidates(raw_candidates: str) -> list[str]:
    """Parse and validate LID candidate locales."""
    candidates: list[str] = []
    seen_bases: set[str] = set()

    for lang in (x.strip() for x in raw_candidates.split(",") if x.strip()):
        if "-" not in lang:
            logging.warning("Skipping invalid locale '%s' (expected format: 'en-US')", lang)
            continue
        
        base = lang.split("-", 1)[0].lower()
        if base in seen_bases:
            logging.warning("Skipping duplicate base language '%s'", base)
            continue
        
        seen_bases.add(base)
        candidates.append(lang)

    if not candidates:
        raise ValueError("No valid LID candidate locales provided.")
    if len(candidates) > 10:
        raise ValueError("Continuous LID supports up to 10 candidate languages.")

    return candidates


# =============================================================================
# Main Entry Point
# =============================================================================

def main() -> None:
    """Main entry point."""
    args = parse_arguments()

    # Configure logging
    log_level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="[%(levelname)s] %(message)s",
    )

    # Validate candidates
    candidates = validate_candidates(args.candidates)

    # Initialize audio format
    audio_format = AudioFormat(sample_rate=args.rate, frame_ms=args.frame_ms)

    # Create microphone streamer
    mic = MicrophoneStreamer(fmt=audio_format, device=args.device)

    # Create LID recognizer
    lid_recognizer, lid_push_stream = create_lid_recognizer(
        host=args.lid,
        audio_format=audio_format,
        candidates=candidates,
    )
    mic.attach_lid_stream(lid_push_stream)

    # Create LID events queue and connect handlers
    lid_events_queue: queue.Queue[LidEvent] = queue.Queue()
    connect_lid_events(lid_recognizer, lid_events_queue)

    # Start LID recognition
    lid_recognizer.start_continuous_recognition()

    # Start microphone capture
    mic.start()

    # Create and start STT manager
    stt_manager = SwitchingSttManager(
        stt_en_host=args.stt_en,
        stt_ar_host=args.stt_ar,
        mic=mic,
        lid_events_queue=lid_events_queue,
        delay_ms=args.delay_ms,
        overlap_ms=args.overlap_ms,
        min_lid_ms=args.min_lid_ms,
        switch_confirmations=args.switch_confirmations,
        show_partials=not args.no_partials,
    )
    stt_manager.start()

    # Setup shutdown handler
    def shutdown(*_) -> None:
        logging.info("Shutting down...")
        stt_manager.stop()
        try:
            lid_recognizer.stop_continuous_recognition()
        except Exception:
            pass
        mic.stop()

    signal.signal(signal.SIGINT, shutdown)

    # Print startup info
    print("\n" + "=" * 60)
    print("Continuous Language Identification + Speech-to-Text")
    print("=" * 60)
    print(f"  LID Host:    {args.lid}")
    print(f"  EN STT Host: {args.stt_en}")
    print(f"  AR STT Host: {args.stt_ar}")
    print(f"  Candidates:  {candidates}")
    print(f"  Delay:       {args.delay_ms}ms | Overlap: {args.overlap_ms}ms")
    print(f"  Min LID:     {args.min_lid_ms}ms | Confirmations: {args.switch_confirmations}")
    print("=" * 60)
    print("Speak in English or Arabic. The system will automatically")
    print("detect and switch between languages.")
    print("Press Ctrl+C to stop.\n")

    # Main loop
    try:
        while True:
            time.sleep(0.2)
    except KeyboardInterrupt:
        shutdown()


if __name__ == "__main__":
    main()
