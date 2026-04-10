import os
import sys
import time
import cv2
import numpy as np
import mss
import win32gui
from ultralytics import YOLO
import threading
from flask import Flask
from flask_socketio import SocketIO
from flask_cors import CORS
from raza_agent import RazaDecisionAgent

# -------------------- SUMO SETUP --------------------
if 'SUMO_HOME' in os.environ:
    sys.path.append(os.path.join(os.environ['SUMO_HOME'], 'tools'))
else:
    raise Exception("Please set SUMO_HOME environment variable")

import traci

TL_ID = "center"
MIN_GREEN = 5
MAX_GREEN = 60
YELLOW = 3
EMERGENCY_HOLD = 10

# -------------------- WEB SERVER --------------------
app = Flask(__name__)
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*")
traffic_state = {
    "phases": {"N": "red", "S": "red", "E": "red", "W": "red"},
    "densities": {"N": 0, "S": 0, "E": 0, "W": 0},
    "reason": "Initializing",
    "step": 0
}

def start_server():
    socketio.run(app, port=5000, debug=False, use_reloader=False)

# -------------------- VISION AGENT --------------------
class VisionAgent:
    def __init__(self):
        print("[INFO] Loading YOLO model...", flush=True)
        self.model = YOLO('yolov8n.pt')
        print("[INFO] YOLO model loaded.", flush=True)
        self.confidence = 0.25

        self.emergency_lower = np.array([90, 80, 50]) # Broader Blue range
        self.emergency_upper = np.array([140, 255, 255])
        self.emergency_threshold = 20  # increased sensitivity per reference

        self.sct = mss.mss()
        self.window_rect = None

        self.rois = {"N": None, "S": None, "E": None, "W": None}

    def initialize_window(self):
        time.sleep(2)  # Give time for the GUI to open
        hwnds = []
        def enum_cb(hwnd, arg):
            if win32gui.IsWindowVisible(hwnd):
                name = win32gui.GetWindowText(hwnd)
                if name:
                    if "SUMO 1." in name and "Visual Studio Code" not in name:
                        hwnds.append(hwnd)

        win32gui.EnumWindows(enum_cb, None)
        if not hwnds:
            print("[WARNING] SUMO-GUI window not found. Using default capture area.", flush=True)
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
            print(f"[ERROR] Capture failed: {e}", flush=True)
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
        annotated = frame.copy()

        for box in results.boxes:
            x1, y1, x2, y2 = map(int, box.xyxy[0])
            cls = int(box.cls[0])
            label = self.model.names[cls]
            if label not in ['car', 'truck', 'bus', 'motorcycle', 'bicycle']: continue
            centroid = ((x1+x2)//2, (y1+y2)//2)
            detections.append({'bbox': (x1, y1, x2, y2), 'centroid': centroid, 'class': label})
            cv2.rectangle(annotated, (x1,y1),(x2,y2),(0,255,0),2)
        return detections, annotated

    def map_to_lanes(self, detections, frame):
        densities = {"N": 0, "S": 0, "E": 0, "W": 0}
        emergency = []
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

        for lane, pts in self.rois.items():
            mask = np.zeros(frame.shape[:2], dtype=np.uint8); cv2.fillPoly(mask, [pts], 255)
            roi_pixels = cv2.bitwise_and(frame, frame, mask=mask)
            hsv = cv2.cvtColor(roi_pixels, cv2.COLOR_BGR2HSV)
            e_mask = cv2.inRange(hsv, self.emergency_lower, self.emergency_upper)
            if cv2.countNonZero(e_mask) >= self.emergency_threshold: emergency.append(lane)
        return densities, emergency

    def draw_rois(self, frame):
        colors = {"N": (255,0,0), "S": (0,255,0), "E": (0,0,255), "W": (255,255,0)}
        for lane, pts in self.rois.items(): cv2.polylines(frame, [pts], True, colors[lane], 2)
        return frame

# -------------------- DECISION AGENT --------------------
class DecisionAgent:
    def __init__(self):
        self.phase_timer = 0
        self.current_phase = None
        self.lanes = ["N", "E", "S", "W"]
        self.wait_time = {lane: 0 for lane in self.lanes}
        self.max_wait = 20  # More aggressive starvation prevention
        self.emergency_cooldown = 0

    def compute_time(self, density):
        # Non-linear adaptive timing: sqrt scaling to handle bursts efficiently
        normalized = min(density, 60.0) / 60.0
        calculated = MIN_GREEN + (normalized**0.8) * (MAX_GREEN - MIN_GREEN)
        return max(MIN_GREEN, min(MAX_GREEN, int(calculated)))

    def decide(self, densities, emergency):
        for lane in self.lanes: 
            if lane != self.current_phase:
                self.wait_time[lane] += 1
        
        # 1. EMERGENCY PRIORITY
        if emergency and self.emergency_cooldown <= 0:
            chosen = max(set(emergency), key=emergency.count)
            self.wait_time[chosen] = 0
            self.emergency_cooldown = 60
            return chosen, EMERGENCY_HOLD, "Direct Emergency Action"
        
        if self.emergency_cooldown > 0:
            self.emergency_cooldown -= 1

        # 2. DYNAMIC PRESSURE SCORING (Replacing Round-Robin)
        # Score = (Density^1.2) * (1 + WaitTime/MaxWait)
        scores = {}
        for lane in self.lanes:
            # If current lane, we don't switch unless forced by starvation or idle
            pressure = (densities[lane]**1.2) * (1 + (self.wait_time[lane] / self.max_wait))
            scores[lane] = pressure

        # Check for starvation boost
        for lane in self.lanes:
            if self.wait_time[lane] > self.max_wait and densities[lane] > 0.1:
                scores[lane] += 100 # Heavy boost to ensure service

        best_lane = max(scores, key=scores.get)
        
        # Only switch if the best lane has significant demand or current is empty
        if scores[best_lane] > 0.5:
            self.wait_time[best_lane] = 0
            return best_lane, self.compute_time(densities[best_lane]), f"Opti-Pressure: {scores[best_lane]:.1f}"

        return None, 0, "Dormant Map"

def get_traci_densities():
    """
    Ground-truth lane density using real SUMO vehicle positions.
    Vehicles are mapped to N/S/E/W based on their angle from the junction center.
    Halting vehicles contribute more weight than slow-moving ones.
    """
    try:
        jx, jy = traci.junction.getPosition(TL_ID)
    except:
        return {"N": 0.0, "S": 0.0, "E": 0.0, "W": 0.0}

    densities = {"N": 0.0, "S": 0.0, "E": 0.0, "W": 0.0}
    emergency_lanes = []
    APPROACH_RADIUS = 500  # Expand to 500m to capture full load

    for vid in traci.vehicle.getIDList():
        try:
            vx, vy = traci.vehicle.getPosition(vid)
            dx, dy = vx - jx, vy - jy
            dist = (dx**2 + dy**2) ** 0.5
            if dist > APPROACH_RADIUS:
                continue

            # Accumulated wait time = priority weight
            type_id = traci.vehicle.getTypeID(vid).lower()
            weight = (2.5 if 'bus' in type_id or 'truck' in type_id else 1.0)
            
            # Map angle from junction → direction
            import math
            angle = math.degrees(math.atan2(dy, dx))
            lane = "W"
            if 45 <= angle < 135: lane = "N"
            elif -135 <= angle < -45: lane = "S"
            elif -45 <= angle < 45: lane = "E"
            
            densities[lane] += weight
            
            # Ground truth emergency detection
            if "ambulance" in type_id:
                emergency_lanes.append(lane)
        except:
            pass

    return densities, list(set(emergency_lanes))

def get_simulation_metrics():
    """Extract Mean Travel Time, Average Waiting Time, and Halting (Queue) Length from current step."""
    vehicles = traci.vehicle.getIDList()
    travel_times = []
    waiting_times = []
    total_halting = 0
    for v in vehicles:
        try:
            depart_time = traci.vehicle.getDeparture(v)
            if depart_time >= 0:
                current_time = traci.simulation.getTime()
                travel_times.append(current_time - depart_time)
                waiting_times.append(traci.vehicle.getAccumulatedWaitingTime(v))
            
            if traci.vehicle.getSpeed(v) < 0.1:
                total_halting += 1
        except Exception:
            pass

    mtt = np.mean(travel_times) if travel_times else 0.0
    awt = np.mean(waiting_times) if waiting_times else 0.0
    return mtt, awt, total_halting

# -------------------- MAIN --------------------
def run(agent_type="heuristic"):
    print(f"\n[INFO] Starting Simulation with Agent: {agent_type.upper()}", flush=True)
    try:
        sumo_cmd = [
            "sumo-gui",
            "-c", "traffic.sumocfg",
            "--start"
        ]
        if 'SUMO_HOME' in os.environ:
            sumo_binary = os.path.join(os.environ['SUMO_HOME'], 'bin', 'sumo-gui')
            if os.path.exists(sumo_binary + '.exe'):
                sumo_cmd[0] = sumo_binary
            elif os.path.exists("C:/Program Files (x86)/Eclipse/Sumo/bin/sumo-gui.exe"):
                sumo_cmd[0] = "C:/Program Files (x86)/Eclipse/Sumo/bin/sumo-gui.exe"
        
        traci.start(sumo_cmd)
    except Exception as e:
        print(f"[ERROR] Could not start SUMO: {e}", flush=True)
        return

    vision = VisionAgent()
    if agent_type.lower() == "raza":
        decision = RazaDecisionAgent()
    else:
        decision = DecisionAgent()
    
    # Start web server thread
    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()
    print("[INFO] Web dashboard server started on http://localhost:5000", flush=True)

    traci.trafficlight.setPhase(TL_ID, 0)
    vision.initialize_window()
    
    frame = vision.capture_screen()
    vision.setup_rois(frame)
    
    last_detections = []
    step = 0
    reason = "Starting up..."
    mtt_history = []
    awt_history = []
    density_history = {"N": [], "S": [], "E": [], "W": []}

    try:
        while traci.simulation.getMinExpectedNumber() > 0 and step < 800:
            frame = vision.capture_screen()
            if step % 5 == 0:
                detections, annotated = vision.detect_vehicles(frame)
                last_detections = detections
            else:
                detections = last_detections
                annotated = frame.copy()

            densities, emergency = vision.map_to_lanes(detections, frame)

            # Use TraCI ground-truth density for decisions (more accurate than vision)
            traci_densities, traci_emergency = get_traci_densities()
            # Blend: use TraCI if it has data, fall back to vision otherwise
            decision_densities = {
                lane: traci_densities[lane] if traci_densities[lane] > 0 else densities[lane]
                for lane in ["N", "S", "E", "W"]
            }
            
            # Combine Vision and TraCI emergency detection
            merged_emergency = list(set(emergency + traci_emergency))

            # Adaptive Termination: End green early if lane is empty
            is_idle = False
            if decision.current_phase and decision.phase_timer > 3: # allow at least 3 steps
                if decision_densities[decision.current_phase] < 0.1:
                    is_idle = True
                    reason = "Adaptive Early Termination"

            should_decide = (decision.phase_timer <= 0) or (len(merged_emergency) > 0) or is_idle
            
            if should_decide:
                phase, green, d_reason = decision.decide(decision_densities, merged_emergency)
                if phase:
                    # Switch phase if it's different or if we ended early due to being idle
                    if phase != decision.current_phase or is_idle:
                        phase_map = {"N": 0, "E": 2, "S": 4, "W": 6}
                        traci.trafficlight.setPhase(TL_ID, phase_map[phase])
                        decision.phase_timer = int(green)
                        decision.current_phase = phase
                        reason = d_reason

            # Update Dashboard State
            current_phase_idx = traci.trafficlight.getPhase(TL_ID)
            # 0=N, 1=N_Y, 2=E, 3=E_Y, 4=S, 5=S_Y, 6=W, 7=W_Y
            ui_phases = {l: "red" for l in ["N", "S", "E", "W"]}
            if current_phase_idx == 0: ui_phases["N"] = "green"
            elif current_phase_idx == 1: ui_phases["N"] = "yellow"
            elif current_phase_idx == 2: ui_phases["E"] = "green"
            elif current_phase_idx == 3: ui_phases["E"] = "yellow"
            elif current_phase_idx == 4: ui_phases["S"] = "green"
            elif current_phase_idx == 5: ui_phases["S"] = "yellow"
            elif current_phase_idx == 6: ui_phases["W"] = "green"
            elif current_phase_idx == 7: ui_phases["W"] = "yellow"

            # Log current state to console and broadcast to web
            traffic_state.update({
                "phases": ui_phases,
                "densities": {k: float(round(v, 2)) for k, v in densities.items()},
                "reason": reason,
                "step": step
            })
            socketio.emit('traffic_update', traffic_state)
            print(f"Step {step} | Phases: {ui_phases} | Densities: {traffic_state['densities']} | Reason: {reason}", flush=True)



            traci.simulationStep()
            time.sleep(0.01)

            if decision.phase_timer > 0:
                decision.phase_timer -= 1
            else:
                if decision.current_phase is not None:
                    phase_map = {"N": 0, "E": 2, "S": 4, "W": 6}
                    yellow_phase = phase_map[decision.current_phase] + 1
                    traci.trafficlight.setPhase(TL_ID, yellow_phase)
                    for _ in range(YELLOW):
                        traci.simulationStep()
                        time.sleep(0.05)
                    decision.current_phase = None
            step += 1
            if step % 50 == 0:
                mtt, awt, _ = get_simulation_metrics()
                if mtt > 0: mtt_history.append(mtt)
                if awt > 0: awt_history.append(awt)
                
                # Record ground-truth lane densities
                td, _ = get_traci_densities()
                for lane in ["N", "S", "E", "W"]:
                    density_history[lane].append(td[lane])
            
    except traci.exceptions.FatalTraCIError:
        print("\n[INFO] SUMO closed by user.", flush=True)
    except Exception as e:
        print(f"\n[ERROR] Simulation Loop Error: {e}", flush=True)
    finally:

        try: traci.close()
        except: pass
        print("\n[INFO] Simulation ended.")

    avg_mtt = np.mean(mtt_history) if mtt_history else 0.0
    avg_awt = np.mean(awt_history) if awt_history else 0.0
    avg_densities = {lane: np.mean(vals) if vals else 0.0 for lane, vals in density_history.items()}
    total_avg_density = sum(avg_densities.values())

    print("\n" + "="*80)
    print("FINAL COMPARISON REPORT (Your Project vs Paper DRL)")
    print("="*80)
    print(f"Mean Travel Time (MTT):      {avg_mtt:.2f}s")
    print(f"Average Waiting Time (AWT):  {avg_awt:.2f}s")
    print(f"Total Avg Density:          {total_avg_density:.2f} (Total Vehicles)")
    print("="*80)
        
    return avg_mtt, avg_awt, avg_densities

if __name__ == "__main__":
    run()