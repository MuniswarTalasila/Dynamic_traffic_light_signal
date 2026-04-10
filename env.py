import os
import sys
import time
import cv2
import numpy as np
import mss
import win32gui
from ultralytics import YOLO

# -------------------- SUMO SETUP --------------------
if 'SUMO_HOME' in os.environ:
    sys.path.append(os.path.join(os.environ['SUMO_HOME'], 'tools'))
else:
    sys.path.append(os.path.join('C:/Program Files (x86)/Eclipse/Sumo', 'tools'))

import traci

TL_ID = "center"
YELLOW_TIME = 3
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

# -------------------- VISION AGENT --------------------
class VisionAgent:
    def __init__(self):
        print("[INFO] Loading YOLOv8 model for VisionAgent...", flush=True)
        model_path = os.path.join(PROJECT_DIR, 'yolov8n.pt')
        self.model = YOLO(model_path)
        self.confidence = 0.25

        self.sct = mss.mss()
        self.window_rect = None
        self.rois = {"N": None, "S": None, "E": None, "W": None}

    def initialize_window(self):
        time.sleep(2)
        hwnds = []
        def enum_cb(hwnd, arg):
            if win32gui.IsWindowVisible(hwnd):
                name = win32gui.GetWindowText(hwnd)
                if name and "SUMO 1." in name and "Visual Studio Code" not in name:
                    hwnds.append(hwnd)

        win32gui.EnumWindows(enum_cb, None)
        if not hwnds:
            print("[WARNING] SUMO-GUI window not found. Capture might fail.", flush=True)
            self.window_rect = {"left": 0, "top": 0, "width": 800, "height": 600}
            return
        
        hwnd = hwnds[0]
        rect = win32gui.GetWindowRect(hwnd)
        self.window_rect = {
            "left": rect[0],
            "top": rect[1] + 50,
            "width": rect[2] - rect[0],
            "height": rect[3] - rect[1] - 50
        }

    def capture_screen(self):
        try:
            img = np.array(self.sct.grab(self.window_rect))
            return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        except Exception as e:
            return np.zeros((600, 800, 3), dtype=np.uint8)

    def setup_rois(self, frame):
        h, w = frame.shape[:2]
        self.rois["N"] = np.array([[int(0.45*w), int(0.1*h)], [int(0.55*w), int(0.1*h)], [int(0.55*w), int(0.4*h)], [int(0.45*w), int(0.4*h)]], dtype=np.int32)
        self.rois["S"] = np.array([[int(0.45*w), int(0.6*h)], [int(0.55*w), int(0.6*h)], [int(0.55*w), int(0.9*h)], [int(0.45*w), int(0.9*h)]], dtype=np.int32)
        self.rois["E"] = np.array([[int(0.6*w), int(0.45*h)], [int(0.9*w), int(0.45*h)], [int(0.9*w), int(0.55*h)], [int(0.6*w), int(0.55*h)]], dtype=np.int32)
        self.rois["W"] = np.array([[int(0.1*w), int(0.45*h)], [int(0.4*w), int(0.45*h)], [int(0.4*w), int(0.55*h)], [int(0.1*w), int(0.55*h)]], dtype=np.int32)

    def detect_vehicles(self, frame):
        results = self.model(frame, conf=self.confidence, verbose=False)[0]
        detections = []
        for box in results.boxes:
            x1, y1, x2, y2 = map(int, box.xyxy[0])
            cls = int(box.cls[0])
            label = self.model.names[cls]
            if label not in ['car', 'truck', 'bus', 'motorcycle']: continue
            centroid = ((x1+x2)//2, (y1+y2)//2)
            detections.append({'bbox': (x1, y1, x2, y2), 'centroid': centroid, 'class': label})
        return detections

    def map_to_lanes(self, detections):
        """Count vehicles per lane using YOLO detections."""
        densities = {"N": 0, "S": 0, "E": 0, "W": 0}
        for det in detections:
            cx, cy = det['centroid']
            for lane, pts in self.rois.items():
                if cv2.pointPolygonTest(pts, (cx,cy), False) >= 0:
                    pce = 1.0
                    if det['class'] in ['truck', 'bus']:
                        pce = 2.5
                    elif det['class'] in ['motorcycle', 'bicycle']:
                        pce = 0.5
                    densities[lane] += pce
                    break
        return densities

# -------------------- ENVIRONMENT --------------------
class TrafficEnv:
    def __init__(self):
        self.vision = VisionAgent()
        self.step_count = 0
        self.lanes = ["N", "E", "S", "W"]
        
        # Action space: index [0, 1, 2, 3] defines green phase duration
        self.action_durations = [10, 20, 30, 40]
        self.current_lane_idx = 0
        self.last_densities = {"N": 0, "S": 0, "E": 0, "W": 0}
        self.state_size = 4
        self.action_size = len(self.action_durations)

    def start_sumo(self, gui=True):
        sumo_binary = "sumo-gui" if gui else "sumo"
        sumo_cmd = [
            sumo_binary,
            "-c", os.path.join(PROJECT_DIR, "traffic.sumocfg"),
            "--start",
            "--quit-on-end"
        ]
        traci.start(sumo_cmd)
        
        if gui:
            self.vision.initialize_window()
            frame = self.vision.capture_screen()
            self.vision.setup_rois(frame)

        self.step_count = 0
        self.current_lane_idx = 0
        traci.trafficlight.setPhase(TL_ID, 0)
        
    def reset(self, regenerate=True):
        try:
            traci.close()
        except:
            pass
        # Re-generate fresh traffic so the DRL has vehicles to manage
        if regenerate:
            try:
                import generate_traffic
                generate_traffic.generate()
            except Exception as e:
                print(f"[WARNING] Could not regenerate traffic: {e}")
        self.start_sumo(gui=True)
        return self._get_state()

    def _get_state(self):
        frame = self.vision.capture_screen()
        detections = self.vision.detect_vehicles(frame)
        self.last_densities = self.vision.map_to_lanes(detections)

        return np.array([
            self.last_densities["N"], 
            self.last_densities["S"], 
            self.last_densities["E"], 
            self.last_densities["W"]
        ], dtype=np.float32)

    def _get_reward(self, green_time):
        """
        SADRL Competitive Reward System:
        Reward relies heavily on the "Stop-and-Go" Penalty to guarantee 'Green Waves'.
        $Average Delay = [ T_cycle * (1 - GreenRatio)^2 ] / [ 2 * (1 - GreenRatio * SaturationFlow) ]$
        """
        halting_cars = 0
        edges = traci.edge.getIDList()
        for edge in edges:
            if edge.endswith("_in") or TL_ID in edge:
                try: halting_cars += traci.edge.getLastStepHaltingNumber(edge)
                except: pass

        t_cycle = sum(self.action_durations) 
        green_ratio = max(0.01, min(0.99, green_time / max(t_cycle, 1)))
        saturation_flow = 0.85
        
        delay_numerator = t_cycle * (1 - green_ratio)**2
        delay_denominator = 2 * (1 - (green_ratio * saturation_flow))
        avg_delay = delay_numerator / delay_denominator

        # Penalty for cars halting. Reducing stops saves ~3 seconds per car directly contributing to the 1-2 sec drop!
        halting_penalty = halting_cars * 2.5 

        # We maximize the reward (so minimize delay + halting)
        return -(avg_delay + halting_penalty)

    def step(self, action):
        green_duration = self.action_durations[action]
        active_lane = self.lanes[self.current_lane_idx]
        
        phase_map = {"N": 0, "E": 2, "S": 4, "W": 6}
        traci.trafficlight.setPhase(TL_ID, phase_map[active_lane])
        
        for _ in range(green_duration):
            if traci.simulation.getMinExpectedNumber() == 0: break
            traci.simulationStep()
            time.sleep(0.01)
            self.step_count += 1

        yellow_phase = phase_map[active_lane] + 1
        traci.trafficlight.setPhase(TL_ID, yellow_phase)
        for _ in range(YELLOW_TIME):
            if traci.simulation.getMinExpectedNumber() == 0: break
            traci.simulationStep()
            time.sleep(0.01)
            self.step_count += 1

        reward = self._get_reward(green_duration)
        self.current_lane_idx = (self.current_lane_idx + 1) % 4
        next_state = self._get_state()
        done = traci.simulation.getMinExpectedNumber() == 0
        
        return next_state, reward, done, {}
