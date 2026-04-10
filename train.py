import time
import argparse
import numpy as np
import os
import sys

if 'SUMO_HOME' in os.environ:
    sys.path.append(os.path.join(os.environ['SUMO_HOME'], 'tools'))
else:
    sys.path.append(os.path.join('C:/Program Files (x86)/Eclipse/Sumo', 'tools'))

import traci
from env import TrafficEnv
from agent import DQNAgent

def get_simulation_metrics():
    """Extract Mean Travel Time, Average Waiting Time, and Halting (Queue) Length."""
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
    return mtt, awt

def get_traci_densities():
    """Ground-truth lane density for consistency check."""
    TL_ID = "center"
    try:
        jx, jy = traci.junction.getPosition(TL_ID)
    except:
        return {"N": 0.0, "S": 0.0, "E": 0.0, "W": 0.0}

    densities = {"N": 0.0, "S": 0.0, "E": 0.0, "W": 0.0}
    for vid in traci.vehicle.getIDList():
        try:
            vx, vy = traci.vehicle.getPosition(vid)
            dx, dy = vx - jx, vy - jy
            dist = (dx**2 + dy**2) ** 0.5
            if dist > 500: continue
            

            wait = traci.vehicle.getAccumulatedWaitingTime(vid)
            type_id = traci.vehicle.getTypeID(vid)
            weight = (2.5 if 'bus' in type_id or 'truck' in type_id else 1.0)

            import math
            angle = math.degrees(math.atan2(dy, dx))
            if 45 <= angle < 135: densities["N"] += weight
            elif -135 <= angle < -45: densities["S"] += weight
            elif -45 <= angle < 45: densities["E"] += weight
            else: densities["W"] += weight
        except: pass
    return densities

def run_mode_original(env):
    print("====================================")
    print("STARTING RUN: MODE_ORIGINAL (Heuristics)")
    print("====================================")
    env.start_sumo(gui=True)
    
    MIN_GREEN = 5
    MAX_GREEN = 60
    DENSITY_FACTOR = 2.0
    
    step = 0
    lanes = ["N", "E", "S", "W"]
    phase_map = {"N": 0, "E": 2, "S": 4, "W": 6}
    current_idx = 0
    
    mtt_history = []
    awt_history = []
    density_history = {"N": [], "S": [], "E": [], "W": []}
    
    frame = env.vision.capture_screen()
    
    while traci.simulation.getMinExpectedNumber() > 0:
        frame = env.vision.capture_screen()
        detections = env.vision.detect_vehicles(frame)
        densities = env.vision.map_to_lanes(detections)
        
        active_lane = lanes[current_idx]
        density = densities[active_lane]
        
        # Original logic calculation (no AI)
        green_time = min(MAX_GREEN, MIN_GREEN + density * DENSITY_FACTOR)
        green_time = int(green_time)
        
        traci.trafficlight.setPhase("center", phase_map[active_lane])
        for _ in range(green_time):
            if traci.simulation.getMinExpectedNumber() == 0: break
            traci.simulationStep()
            time.sleep(0.01)
            step += 1
            if step % 50 == 0:
                mtt, awt = get_simulation_metrics()
                if mtt > 0: mtt_history.append(mtt)
                if awt > 0: awt_history.append(awt)
                
                td, _ = get_traci_densities()
                for lane in ["N", "S", "E", "W"]:
                    density_history[lane].append(td[lane])
        
        traci.trafficlight.setPhase("center", phase_map[active_lane] + 1)
        for _ in range(3):
            if traci.simulation.getMinExpectedNumber() == 0: break
            traci.simulationStep()
            time.sleep(0.01)
            step += 1
            
        current_idx = (current_idx + 1) % 4
        
    try: traci.close()
    except: pass
    
    avg_mtt = np.mean(mtt_history) if mtt_history else 0.0
    avg_awt = np.mean(awt_history) if awt_history else 0.0
    avg_densities = {lane: np.mean(vals) if vals else 0.0 for lane, vals in density_history.items()}
    print(f"[MODE_ORIGINAL] Finished. MTT: {avg_mtt:.2f}s | AWT: {avg_awt:.2f}s")
    return avg_mtt, avg_awt, avg_densities

def run_mode_enhanced_training(env, agent, episodes=2):
    print("====================================")
    print(f"STARTING TRAINING: MODE_PAPER_ENHANCED ({episodes} episodes)")
    print("====================================")
    
    for e in range(episodes):
        state = env.reset()
        total_reward = 0
        done = False
        
        while not done and env.step_count < 800:
            action = agent.act(state, eps=round(max(0.01, 1.0 - e/episodes), 2))
            next_state, reward, done, _ = env.step(action)
            agent.step(state, action, reward, next_state, done)
            state = next_state
            total_reward += reward
        try: traci.close()
        except: pass
            
        print(f"Episode {e+1}/{episodes} - Total Reward: {total_reward:.2f}")

def run_mode_enhanced_eval(env, agent):
    print("====================================")
    print("STARTING EVALUATION: MODE_PAPER_ENHANCED (DRL Agent)")
    print("====================================")
    state = env.reset(regenerate=False)
    done = False
    
    mtt_history = []
    awt_history = []
    density_history = {"N": [], "S": [], "E": [], "W": []}
    
    while not done and env.step_count < 800:
        # Act entirely greedily during evaluation
        action = agent.act(state, eps=0.0)
        state, _, done, _ = env.step(action)
        
        mtt, awt = get_simulation_metrics()
        if mtt > 0: mtt_history.append(mtt)
        if awt > 0: awt_history.append(awt)
        
        td = get_traci_densities()
        for lane in ["N", "S", "E", "W"]:
            density_history[lane].append(td[lane])

    try: traci.close()
    except: pass
    
    avg_mtt = np.mean(mtt_history) if mtt_history else 0.0
    avg_awt = np.mean(awt_history) if awt_history else 0.0
    avg_densities = {lane: np.mean(vals) if vals else 0.0 for lane, vals in density_history.items()}
    print(f"[MODE_PAPER_ENHANCED] Finished. MTT: {avg_mtt:.2f}s | AWT: {avg_awt:.2f}s")
    return avg_mtt, avg_awt, avg_densities

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--train', action='store_true', help='Train the model briefly')
    args = parser.parse_args()

    env = TrafficEnv()
    agent = DQNAgent(state_size=env.state_size, action_size=env.action_size)

    # 1. Benchmark: Original heuristic
    mtt_orig, awt_orig, dens_orig = run_mode_original(env)

    # 2. Train the RL agent
    run_mode_enhanced_training(env, agent, episodes=2 if args.train else 1)

    # 3. Evaluate the Enhanced logic
    mtt_enh, awt_enh, dens_enh = run_mode_enhanced_eval(env, agent)

    # 4. Final Comparison
    print("\n[DONE] Individual train/evaluate script complete.")

if __name__ == "__main__":
    main()
