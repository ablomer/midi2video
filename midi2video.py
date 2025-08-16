#!/usr/bin/env python3
"""
MIDI to Piano Roll Video Converter

This program converts MIDI files into piano roll learning videos,
featuring a piano keyboard at the bottom and falling notes from the top.

Author: AI Assistant
License: MIT
"""

import argparse
import cv2
import numpy as np
import mido
from PIL import Image, ImageDraw, ImageFont
import os
import sys
from typing import List, Tuple, Dict, Optional
import pretty_midi
from moviepy import VideoClip, AudioFileClip, CompositeVideoClip
import tempfile


class PianoRollVideoGenerator:
    def __init__(self, 
                 width: int = 1920, 
                 height: int = 1080,
                 fps: int = 30,
                 falling_speed: float = 200.0,  # pixels per second
                 note_height: int = 20,
                 piano_height_percent: float = 0.12,  # Decimal of video height (0.12  * 1080 ≈ 130px)
                 show_guide_lines: bool = False,
                 show_note_names: bool = False,
                 show_time_text: bool = False,
                 color_mode: str = "note",
                 repeated_note_gap: float = 0.05,
                 corner_text: Optional[str] = None,
                 end_padding: float = 0.0):
        
        self.width = width
        self.height = height
        self.fps = fps
        self.falling_speed = falling_speed
        self.note_height = note_height
        self.piano_height_percent = piano_height_percent
        
        # Calculate actual piano height in pixels from decimal
        self.piano_height = int(height * piano_height_percent)
        
        self.show_guide_lines = show_guide_lines
        self.show_note_names = show_note_names
        self.show_time_text = show_time_text
        self.repeated_note_gap = repeated_note_gap
        self.corner_text = corner_text
        self.end_padding = end_padding
        
        # Validate and set color mode
        valid_color_modes = ["note", "track", "single"]
        if color_mode not in valid_color_modes:
            raise ValueError(f"Invalid color_mode '{color_mode}'. Must be one of: {valid_color_modes}")
        self.color_mode = color_mode
        
        # Piano configuration
        self.piano_y = height - self.piano_height
        self.falling_area_height = self.piano_y
        
        # Note range (88 keys from A0 to C8)
        self.min_note = 21  # A0
        self.max_note = 108  # C8
        self.num_keys = self.max_note - self.min_note + 1
        
        # Key dimensions - scale to fill entire width
        # Calculate total piano width needed (52 white keys)
        total_white_keys = 52  # Standard piano has 52 white keys
        
        # Calculate white key width to fill entire width
        self.white_key_width = width // total_white_keys
        self.black_key_width = int(self.white_key_width * 0.6)
        
        # Calculate total piano width
        self.total_piano_width = total_white_keys * self.white_key_width
        
        # If there are remaining pixels, distribute them by increasing key width
        remaining_pixels = width - self.total_piano_width
        if remaining_pixels > 0:
            # Add 1 pixel to each key until we fill the width
            keys_to_extend = min(remaining_pixels, total_white_keys)
            self.white_key_width += 1
            self.black_key_width = int(self.white_key_width * 0.6)
            self.total_piano_width = total_white_keys * self.white_key_width
        
        # Colors
        self.bg_color = (20, 20, 20)  # Dark background
        self.white_key_color = (245, 245, 245)
        self.black_key_color = (25, 25, 25)
        self.white_key_pressed_color = (100, 150, 255)
        self.black_key_pressed_color = (80, 120, 200)
        
        # Note colors by note name (for color_mode="note")
        self.note_colors = {
            'C': (255, 100, 100),   # Red
            'C#': (255, 150, 100),  # Orange-red
            'D': (255, 200, 100),   # Orange
            'D#': (255, 255, 100),  # Yellow
            'E': (150, 255, 100),   # Yellow-green
            'F': (100, 255, 100),   # Green
            'F#': (100, 255, 150),  # Green-cyan
            'G': (100, 255, 255),   # Cyan
            'G#': (100, 150, 255),  # Cyan-blue
            'A': (100, 100, 255),   # Blue
            'A#': (150, 100, 255),  # Blue-purple
            'B': (255, 100, 255),   # Purple
        }
        
        # Track colors (for color_mode="track")
        self.track_colors = [
            (255, 100, 100),   # Red
            (100, 255, 100),   # Green  
            (100, 100, 255),   # Blue
            (255, 255, 100),   # Yellow
            (255, 100, 255),   # Magenta
            (100, 255, 255),   # Cyan
            (255, 150, 100),   # Orange
            (150, 100, 255),   # Purple
            (255, 200, 100),   # Light orange
            (100, 255, 150),   # Light green
            (150, 255, 100),   # Yellow-green
            (255, 100, 150),   # Pink
            (100, 150, 255),   # Light blue
            (200, 100, 255),   # Light purple
            (255, 255, 150),   # Light yellow
            (150, 255, 255),   # Light cyan
        ]
        
        # Single color (for color_mode="single")
        self.single_color = (100, 150, 255)  # Nice blue
        
        # Initialize key positions
        self._calculate_key_positions()
        
        # MIDI events storage
        self.note_events = []
        self.duration = 0
    
    def _calculate_key_positions(self):
        """Calculate the position and type of each piano key."""
        self.key_positions = {}
        self.key_types = {}  # 'white' or 'black'
        
        # Define which notes in an octave are white vs black keys
        # 0=C, 1=C#, 2=D, 3=D#, 4=E, 5=F, 6=F#, 7=G, 8=G#, 9=A, 10=A#, 11=B
        white_keys_in_octave = [0, 2, 4, 5, 7, 9, 11]  # C, D, E, F, G, A, B
        black_keys_in_octave = [1, 3, 6, 8, 10]         # C#, D#, F#, G#, A#
        
        # First pass: Calculate all white key positions
        white_key_index = 0
        white_key_positions = {}  # Map note_num -> white_key_index for reference
        
        for note_num in range(self.min_note, self.max_note + 1):
            note_in_octave = note_num % 12
            
            if note_in_octave in white_keys_in_octave:
                self.key_types[note_num] = 'white'
                self.key_positions[note_num] = white_key_index * self.white_key_width
                white_key_positions[note_num] = white_key_index
                white_key_index += 1
            else:
                self.key_types[note_num] = 'black'
        
        # Second pass: Calculate black key positions based on white key positions
        for note_num in range(self.min_note, self.max_note + 1):
            if self.key_types[note_num] == 'black':
                note_in_octave = note_num % 12
                
                # Find the correct white keys this black key should be between
                if note_in_octave == 1:    # C#: between C and D
                    left_white = note_num - 1   # C
                    right_white = note_num + 1  # D
                elif note_in_octave == 3:  # D#: between D and E  
                    left_white = note_num - 1   # D
                    right_white = note_num + 1  # E
                elif note_in_octave == 6:  # F#: between F and G
                    left_white = note_num - 1   # F
                    right_white = note_num + 1  # G
                elif note_in_octave == 8:  # G#: between G and A
                    left_white = note_num - 1   # G  
                    right_white = note_num + 1  # A
                elif note_in_octave == 10: # A#: between A and B
                    left_white = note_num - 1   # A
                    right_white = note_num + 1  # B
                else:
                    # Fallback (shouldn't happen)
                    left_white = note_num - 1
                    right_white = note_num + 1
                
                # Calculate position between the two white keys
                if left_white in self.key_positions and right_white in self.key_positions:
                    left_pos = self.key_positions[left_white]
                    right_pos = self.key_positions[right_white] 
                    # Position black key between right edge of left key and left edge of right key
                    left_edge_end = left_pos + self.white_key_width
                    right_edge_start = right_pos
                    black_pos = (left_edge_end + right_edge_start) // 2
                    self.key_positions[note_num] = black_pos
                else:
                    # Fallback if we can't find adjacent white keys
                    self.key_positions[note_num] = 0
    
    def _get_note_name(self, note_num: int) -> str:
        """Get the note name (C, C#, D, etc.) from MIDI note number."""
        note_names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
        return note_names[note_num % 12]
    
    def _get_note_color(self, note_event: dict) -> tuple:
        """Get the color for a note based on the current color mode."""
        if self.color_mode == "note":
            # Color by note name (C, D, E, etc.)
            note_name = self._get_note_name(note_event['pitch'])
            return self.note_colors[note_name]
        elif self.color_mode == "track":
            # Color by MIDI track
            track_index = note_event['track']
            return self.track_colors[track_index % len(self.track_colors)]
        elif self.color_mode == "single":
            # Single color for all notes
            return self.single_color
        else:
            # Fallback (shouldn't happen due to validation)
            return self.single_color
    
    def load_midi(self, midi_path: str):
        """Load and parse MIDI file."""
        try:
            # Use pretty_midi for better parsing
            midi_data = pretty_midi.PrettyMIDI(midi_path)
            self.duration = midi_data.get_end_time() + self.end_padding
            
            self.note_events = []
            
            # Extract all note events from all instruments
            for track_index, instrument in enumerate(midi_data.instruments):
                if not instrument.is_drum:  # Skip drum tracks
                    for note in instrument.notes:
                        if self.min_note <= note.pitch <= self.max_note:
                            self.note_events.append({
                                'pitch': note.pitch,
                                'start': note.start,
                                'end': note.end,
                                'velocity': note.velocity,
                                'track': track_index
                            })
            
            # Sort events by start time
            self.note_events.sort(key=lambda x: x['start'])
            
            # Process repeated notes to create visible gaps
            self._process_repeated_notes()
            
            print(f"Loaded MIDI: {len(self.note_events)} notes, duration: {self.duration:.2f}s")
            if self.repeated_note_gap > 0:
                print(f"Repeated note gap: {self.repeated_note_gap:.3f}s")
            if self.end_padding > 0:
                print(f"End padding: {self.end_padding:.2f}s")
            
        except Exception as e:
            print(f"Error loading MIDI file: {e}")
            sys.exit(1)
    
    def _process_repeated_notes(self):
        """Process repeated notes to create visible gaps for better visual feedback."""
        # Group notes by pitch
        notes_by_pitch = {}
        for event in self.note_events:
            pitch = event['pitch']
            if pitch not in notes_by_pitch:
                notes_by_pitch[pitch] = []
            notes_by_pitch[pitch].append(event)
        
        # Process each pitch for repeated notes
        gap_duration = self.repeated_note_gap  # Configurable gap for visual feedback
        
        # If gap is 0, skip processing (feature disabled)
        if gap_duration <= 0:
            return
        
        for pitch, events in notes_by_pitch.items():
            if len(events) < 2:
                continue  # No repeated notes for this pitch
            
            # Sort events by start time for this pitch
            events.sort(key=lambda x: x['start'])
            
            for i in range(len(events) - 1):
                current_event = events[i]
                next_event = events[i + 1]
                
                # Check if the next note starts very close to the end of the current note
                time_gap = next_event['start'] - current_event['end']
                
                # If the gap is very small (less than 100ms), create a visible gap
                if time_gap < 0.1:
                    # Shorten the current note to create a gap
                    new_end_time = next_event['start'] - gap_duration
                    
                    # Ensure we don't make the note too short (minimum 20ms)
                    min_duration = 0.02
                    if new_end_time - current_event['start'] >= min_duration:
                        current_event['end'] = new_end_time
                    else:
                        # If the note would be too short, just shorten it by a smaller amount
                        current_event['end'] = current_event['start'] + min_duration
    
    def _draw_piano_keyboard(self, pressed_notes: dict) -> np.ndarray:
        """Draw the piano keyboard at the bottom of the frame."""
        # Create keyboard image
        keyboard = np.full((self.piano_height, self.width, 3), self.bg_color, dtype=np.uint8)
        
        # Draw white keys first
        for note_num in range(self.min_note, self.max_note + 1):
            if self.key_types[note_num] == 'white':
                x = self.key_positions[note_num]
                
                # Use the note's color if pressed, otherwise use default white key color
                if note_num in pressed_notes:
                    color = pressed_notes[note_num]
                else:
                    color = self.white_key_color
                
                # Draw white key
                cv2.rectangle(keyboard, 
                            (x, 0),
                            (x + self.white_key_width - 1, self.piano_height - 1),
                            color, -1)
                
                # Draw border
                cv2.rectangle(keyboard, 
                            (x, 0), 
                            (x + self.white_key_width - 1, self.piano_height - 1),
                            (100, 100, 100), 1)
        
        # Draw black keys on top
        for note_num in range(self.min_note, self.max_note + 1):
            if self.key_types[note_num] == 'black':
                x = self.key_positions[note_num] - self.black_key_width // 2
                
                # Use the note's color if pressed, otherwise use default black key color
                if note_num in pressed_notes:
                    color = pressed_notes[note_num]
                else:
                    color = self.black_key_color
                
                # Draw black key
                black_key_height = int(self.piano_height * 0.6)
                cv2.rectangle(keyboard,
                            (x, 0),
                            (x + self.black_key_width, black_key_height),
                            color, -1)
                
                # Draw border
                cv2.rectangle(keyboard,
                            (x, 0),
                            (x + self.black_key_width, black_key_height),
                            (80, 80, 80), 1)
        
        # Draw note names if enabled
        if self.show_note_names:
            self._draw_note_names(keyboard)
        
        return keyboard
    
    def _draw_note_names(self, keyboard: np.ndarray):
        """Draw note names on white piano keys only (black keys are too small)."""
        # Scale font based on resolution for sharper text
        base_width = 1920
        font_scale = max(0.5, (self.width / base_width) * 0.7)
        thickness = max(1, int((self.width / base_width) * 2))
        
        # Use a cleaner font for better readability
        font = cv2.FONT_HERSHEY_DUPLEX  # Cleaner than SIMPLEX
        
        # Color for text (dark gray on white keys)
        text_color = (40, 40, 40)  # Slightly darker for better contrast
        
        # Only draw on white keys (black keys are too small for readable text)
        for note_num in range(self.min_note, self.max_note + 1):
            if note_num in self.key_positions and self.key_types[note_num] == 'white':
                # Get note name (just the note, like "C", "D", "E", etc.)
                note_name = self._get_note_name(note_num)
                
                # Position text on white keys
                x = self.key_positions[note_num]
                
                # Calculate text size to center it
                (text_width, text_height), _ = cv2.getTextSize(note_name, font, font_scale, thickness)
                
                # Center text horizontally on the key
                text_x = x + (self.white_key_width - text_width) // 2
                
                # Position text near the bottom of the key with some padding
                # Scale padding based on piano height
                padding = max(8, int(self.piano_height * 0.12))
                text_y = self.piano_height - padding
                
                # Draw text with anti-aliasing for smoother appearance
                cv2.putText(keyboard, note_name, (text_x, text_y),
                          font, font_scale, text_color, thickness, cv2.LINE_AA)
    
    def _draw_corner_text(self, frame: np.ndarray):
        """Draw corner text with semi-transparent background."""
        if not self.corner_text:
            return
        
        # Scale font based on resolution
        base_width = 1920
        font_scale = max(0.6, (self.width / base_width) * 0.8)
        thickness = max(1, int((self.width / base_width) * 2))
        
        # Use a clean font
        font = cv2.FONT_HERSHEY_DUPLEX
        
        # Calculate text size
        (text_width, text_height), _ = cv2.getTextSize(self.corner_text, font, font_scale, thickness)
        
        # Position in top-right corner with padding
        padding = max(20, int(self.width * 0.02))
        text_x = padding
        text_y = text_height + padding
        
        # Create semi-transparent background rectangle
        bg_padding = max(10, int(self.width * 0.01))
        bg_x1 = text_x - bg_padding
        bg_y1 = text_y - text_height - bg_padding
        bg_x2 = text_x + text_width + bg_padding
        bg_y2 = text_y + bg_padding
        
        # Create a copy of the frame for the background
        bg_frame = frame.copy()
        
        # Draw semi-transparent background (dark with alpha)
        overlay = bg_frame.copy()
        cv2.rectangle(overlay, (bg_x1, bg_y1), (bg_x2, bg_y2), (0, 0, 0), -1)
        
        # Apply transparency (alpha blending)
        alpha = 0.7  # 70% opacity
        cv2.addWeighted(overlay, alpha, bg_frame, 1 - alpha, 0, frame)
        
        # Draw text in white
        text_color = (255, 255, 255)
        cv2.putText(frame, self.corner_text, (text_x, text_y),
                   font, font_scale, text_color, thickness, cv2.LINE_AA)
    
    def _draw_guide_lines(self, falling_area: np.ndarray):
        """Draw subtle vertical guide lines showing piano key positions."""
        # Define line colors
        line_color = (40, 40, 40)          # Subtle gray for regular lines
        octave_line_color = (80, 80, 80)   # Darker gray for C note lines (octave markers)
        black_line_color = (60, 60, 60)    # Slightly more visible for black keys
        
        # Draw vertical lines for each piano key
        for note_num in range(self.min_note, self.max_note + 1):
            if note_num in self.key_positions:
                if self.key_types[note_num] == 'white':
                    # Draw lines at white key boundaries
                    x_left = self.key_positions[note_num]
                    x_right = x_left + self.white_key_width
                    
                    # Check if this is a C note (octave marker)
                    is_c_note = (note_num % 12) == 0
                    left_line_color = octave_line_color if is_c_note else line_color
                    
                    # Left edge line (darker for C notes)
                    cv2.line(falling_area, 
                           (x_left, 0), 
                           (x_left, self.falling_area_height - 1),
                           left_line_color, 1)
                    
                    # Right edge line (normal color)
                    if x_right < self.width:
                        cv2.line(falling_area, 
                               (x_right, 0), 
                               (x_right, self.falling_area_height - 1),
                               line_color, 1)
                
                elif self.key_types[note_num] == 'black':
                    # Draw center line for black keys
                    x_center = self.key_positions[note_num]
                    
                    cv2.line(falling_area, 
                           (x_center, 0), 
                           (x_center, self.falling_area_height - 1),
                           black_line_color, 1)
    
    def _draw_falling_notes(self, current_time: float) -> np.ndarray:
        """Draw falling notes above the keyboard."""
        # Create falling notes area
        falling_area = np.full((self.falling_area_height, self.width, 3), self.bg_color, dtype=np.uint8)
        
        # Draw guide lines if enabled
        if self.show_guide_lines:
            self._draw_guide_lines(falling_area)
        
        # Look ahead time for notes to start falling
        lookahead_time = self.falling_area_height / self.falling_speed
        
        for note_event in self.note_events:
            note_start = note_event['start']
            note_end = note_event['end']
            note_pitch = note_event['pitch']
            
            # Check if note should be visible (starts falling lookahead_time before it should be pressed)
            if note_start - lookahead_time <= current_time <= note_end:
                # Calculate how long the note has been falling
                # When current_time == note_start, the note should reach the bottom (piano)
                time_until_press = note_start - current_time
                y_bottom = int(self.falling_area_height - (time_until_press * self.falling_speed))
                
                # Calculate note length in pixels
                note_duration = note_end - note_start
                note_length = int(note_duration * self.falling_speed)
                y_top = y_bottom - note_length
                
                # Only draw if note is visible in the falling area
                if y_bottom >= 0 and y_top <= self.falling_area_height:
                    # Get note color based on color mode
                    color = self._get_note_color(note_event)
                    
                    # Get key position
                    if note_pitch in self.key_positions:
                        x = self.key_positions[note_pitch]
                        
                        if self.key_types[note_pitch] == 'white':
                            width = self.white_key_width - 4
                            x += 2
                        else:
                            width = self.black_key_width - 2
                            x = x - self.black_key_width // 2 + 1
                        
                        # Clamp coordinates to visible area
                        y_top = max(0, min(y_top, self.falling_area_height))
                        y_bottom = max(0, min(y_bottom, self.falling_area_height))
                        
                        if y_bottom > y_top:
                            # Draw note rectangle
                            cv2.rectangle(falling_area,
                                        (x, y_top),
                                        (x + width, y_bottom),
                                        color, -1)
                            
                            # Draw note border
                            cv2.rectangle(falling_area,
                                        (x, y_top),
                                        (x + width, y_bottom),
                                        (0, 0, 0), 1)
        
        return falling_area
    
    def _get_pressed_notes(self, current_time: float) -> dict:
        """Get the dictionary of notes that should be pressed at the current time, mapped to their colors."""
        pressed_notes = {}
        
        for note_event in self.note_events:
            if note_event['start'] <= current_time <= note_event['end']:
                note_pitch = note_event['pitch']
                # If multiple notes of the same pitch are pressed, use the first one's color
                if note_pitch not in pressed_notes:
                    pressed_notes[note_pitch] = self._get_note_color(note_event)
        
        return pressed_notes
    
    def generate_frame(self, t: float) -> np.ndarray:
        """Generate a single frame at time t."""
        # Create main frame
        frame = np.full((self.height, self.width, 3), self.bg_color, dtype=np.uint8)
        
        # Get currently pressed notes
        pressed_notes = self._get_pressed_notes(t)
        
        # Draw falling notes
        falling_notes = self._draw_falling_notes(t)
        frame[:self.falling_area_height] = falling_notes
        
        # Draw piano keyboard
        keyboard = self._draw_piano_keyboard(pressed_notes)
        frame[self.piano_y:] = keyboard
        
        # Add time indicator (optional)
        if self.show_time_text:
            time_text = f"Time: {t:.2f}s"
            cv2.putText(frame, time_text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
        
        # Draw corner text (optional)
        if self.corner_text:
            self._draw_corner_text(frame)
        
        return frame
    
    def create_video(self, output_path: str, audio_path: Optional[str] = None):
        """Create the final video file."""
        print(f"Generating video: {output_path}")
        print(f"Duration: {self.duration:.2f}s, FPS: {self.fps}")
        
        def make_frame(t):
            frame = self.generate_frame(t)
            # Convert BGR to RGB for moviepy
            return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        
        # Create video clip
        video_clip = VideoClip(make_frame, duration=self.duration).with_fps(self.fps)
        
        # Add audio if provided
        if audio_path and os.path.exists(audio_path):
            audio_clip = AudioFileClip(audio_path)
            if audio_clip.duration < self.duration:
                print("Warning: Audio is shorter than video")
            elif audio_clip.duration > self.duration:
                audio_clip = audio_clip.subclip(0, self.duration)
            
            final_clip = video_clip.set_audio(audio_clip)
        else:
            final_clip = video_clip
        
        # Write video file
        final_clip.write_videofile(
            output_path,
            fps=self.fps,
            codec='libx264',
            audio_codec='aac' if audio_path else None,
            temp_audiofile='temp-audio.m4a',
            remove_temp=True
        )
        
        print(f"Video saved: {output_path}")


def convert_midi_to_audio(midi_path: str, output_audio_path: str, soundfont_path: Optional[str] = None):
    """Convert MIDI to audio using FluidSynth (if available)."""
    try:
        if soundfont_path and os.path.exists(soundfont_path):
            sf_arg = f"-F {soundfont_path}"
        else:
            sf_arg = ""
        
        cmd = f'fluidsynth {sf_arg} "{midi_path}" -T wav -F "{output_audio_path}" -r 44100'
        result = os.system(cmd)
        
        if result == 0:
            print(f"Audio generated: {output_audio_path}")
            return True
        else:
            print("FluidSynth not available or failed. Video will be generated without audio.")
            return False
            
    except Exception as e:
        print(f"Error generating audio: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Convert MIDI files to piano roll videos")
    parser.add_argument("midi_file", help="Input MIDI file path")
    parser.add_argument("-o", "--output", help="Output video file path", default=None)
    parser.add_argument("--width", type=int, default=1920, help="Video width (default: 1920)")
    parser.add_argument("--height", type=int, default=1080, help="Video height (default: 1080)")
    parser.add_argument("--fps", type=int, default=30, help="Frames per second (default: 30)")
    parser.add_argument("--speed", type=float, default=200.0, help="Note falling speed in pixels/second (default: 200)")
    parser.add_argument("--piano-height", type=float, default=0.12, help="Height of piano keyboard as decimal of video height (default: 0.12 = 130px at 1080p)")
    parser.add_argument("--audio", help="Audio file to use (if not provided, will try to generate from MIDI)")
    parser.add_argument("--soundfont", help="SoundFont file for audio generation")
    parser.add_argument("--no-audio", action="store_true", help="Generate video without audio")
    parser.add_argument("--guide-lines", action="store_true", help="Show subtle vertical guide lines for piano keys")
    parser.add_argument("--note-names", action="store_true", help="Show note names on piano keys")
    parser.add_argument("--time-text", action="store_true", help="Show time indicator text on video")
    parser.add_argument("--color-mode", choices=["note", "track", "single"], default="note", 
                       help="Color mode: 'note' (by note name), 'track' (by MIDI track), 'single' (one color)")
    parser.add_argument("--repeated-note-gap", type=float, default=0.05, 
                       help="Gap duration in seconds for repeated notes (default: 0.05, use 0 to disable)")
    parser.add_argument("--end-padding", type=float, default=0.0,
                       help="Additional seconds to add after the last note ends (default: 0.0)")
    parser.add_argument("--corner-text", help="Text to display in the top-right corner of the video")
    
    args = parser.parse_args()
    
    # Validate input file
    if not os.path.exists(args.midi_file):
        print(f"Error: MIDI file not found: {args.midi_file}")
        sys.exit(1)
    
    # Set output path
    if args.output is None:
        base_name = os.path.splitext(args.midi_file)[0]
        args.output = f"{base_name}_piano_roll.mp4"
    
    # Create video generator
    generator = PianoRollVideoGenerator(
        width=args.width,
        height=args.height,
        fps=args.fps,
        falling_speed=args.speed,
        piano_height_percent=args.piano_height,
        show_guide_lines=args.guide_lines,
        show_note_names=args.note_names,
        show_time_text=args.time_text,
        color_mode=args.color_mode,
        repeated_note_gap=args.repeated_note_gap,
        corner_text=args.corner_text,
        end_padding=args.end_padding
    )
    
    # Load MIDI file
    generator.load_midi(args.midi_file)
    
    # Handle audio
    audio_path = None
    if not args.no_audio:
        if args.audio and os.path.exists(args.audio):
            audio_path = args.audio
        else:
            # Try to generate audio from MIDI
            temp_audio = os.path.splitext(args.output)[0] + "_temp.wav"
            if convert_midi_to_audio(args.midi_file, temp_audio, args.soundfont):
                audio_path = temp_audio
    
    # Generate video
    try:
        generator.create_video(args.output, audio_path)
        
        # Clean up temporary audio file
        if audio_path and "temp" in audio_path and os.path.exists(audio_path):
            os.remove(audio_path)
            
    except Exception as e:
        print(f"Error generating video: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main() 