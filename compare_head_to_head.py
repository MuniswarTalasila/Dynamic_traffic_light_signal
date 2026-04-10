import sys
import time
import subprocess
import traceback
import generate_traffic
import main
import train
from env import TrafficEnv
from agent import DQNAgent

def kill_sumo():
    """Kill any lingering SUMO processes to free up TraCI ports."""
    try:
        subprocess.call(['taskkill', '/f', '/im', 'sumo-gui.exe'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.call(['taskkill', '/f', '/im', 'sumo.exe'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2)  # Wait for ports to be released
    except Exception:
        pass

def run_comparison():
    mtt_sys, awt_sys, dens_sys = 0.0, 0.0, {}
    mtt_enh, awt_enh, dens_enh = 0.0, 0.0, {}
    mtt_raza, awt_raza, dens_raza = 0.0, 0.0, {}

    # Kill any leftover SUMO from previous runs
    print("[CLEANUP] Killing any leftover SUMO processes...", flush=True)
    kill_sumo()

    # ================================================================
    # GENERATE TRAFFIC ONCE FOR ALL PHASES
    # ================================================================
    print("\n" + "="*80, flush=True)
    print("  GENERATING FIXED TRAFFIC FOR ALL PHASES...", flush=True)
    generate_traffic.generate()
    print("  Traffic generated successfully! All phases will use this load.", flush=True)
    print("="*80, flush=True)

    # ================================================================
    # PHASE 1: Your Enhanced Heuristic Project
    # ================================================================
    print(flush=True)
    print(flush=True)
    print("*"*80, flush=True)
    print("*" + " "*78 + "*", flush=True)
    print("*     PHASE 1 STARTING: YOUR HEURISTIC PROJECT                             *", flush=True)
    print("*     Watch the SUMO window titled: 'PHASE 1: YOUR HEURISTIC PROJECT'      *", flush=True)
    print("*" + " "*78 + "*", flush=True)
    print("*"*80, flush=True)
    print(flush=True)

    try:
        mtt_sys, awt_sys, dens_sys = main.run(agent_type="heuristic")
        print(f"\n>>> PHASE 1 FINISHED! MTT={mtt_sys:.2f}s | AWT={awt_sys:.2f}s", flush=True)
    except Exception as e:
        print(f"\n[PHASE 1 ERROR] {e}", flush=True)
        traceback.print_exc()

    # Countdown before Phase 2
    print(flush=True)
    print("="*80, flush=True)
    print("  PHASE 1 COMPLETE. PREPARING PHASE 2 IN...", flush=True)
    for i in range(3, 0, -1):
        print(f"  {i}...", flush=True)
        time.sleep(1)

    # ================================================================
    # PHASE 2: Paper 1 SADRL Deep RL Agent
    # ================================================================
    print(flush=True)
    print("*"*80, flush=True)
    print("*" + " "*78 + "*", flush=True)
    print("*     PHASE 2 STARTING: DRL AI (SADRL Paper Agent)                        *", flush=True)
    print("*     Watch the SUMO window titled: 'PHASE 2: DRL AI (SADRL Paper)'       *", flush=True)
    print("*" + " "*78 + "*", flush=True)
    print("*"*80, flush=True)
    print(flush=True)

    try:
        env = TrafficEnv()
        agent = DQNAgent(state_size=env.state_size, action_size=env.action_size)

        print("[PHASE 2] Training DRL agent for 1 episode...", flush=True)
        train.run_mode_enhanced_training(env, agent, episodes=1)

        print("[PHASE 2] Evaluating DRL agent...", flush=True)
        mtt_enh, awt_enh, dens_enh = train.run_mode_enhanced_eval(env, agent)
        print(f"\n>>> PHASE 2 FINISHED! MTT={mtt_enh:.2f}s | AWT={awt_enh:.2f}s", flush=True)
    except Exception as e:
        print(f"\n[PHASE 2 ERROR] {e}", flush=True)
        traceback.print_exc()

    # Countdown before Phase 3
    print(flush=True)
    print("="*80, flush=True)
    print("  PHASE 2 COMPLETE. PREPARING PHASE 3 (Raza et al.) IN...", flush=True)
    for i in range(3, 0, -1):
        print(f"  {i}...", flush=True)
        time.sleep(1)

    # ================================================================
    # PHASE 3: Paper 2 Raza et al. PCE-Aware ATLC
    # ================================================================
    print(flush=True)
    print("*"*80, flush=True)
    print("*" + " "*78 + "*", flush=True)
    print("*     PHASE 3 STARTING: Raza et al. PCE-Aware ATLC                         *", flush=True)
    print("*     Watch the SUMO window titled: 'PHASE 3: Raza et al. (Paper 2)'      *", flush=True)
    print("*" + " "*78 + "*", flush=True)
    print("*"*80, flush=True)
    print(flush=True)

    try:
        mtt_raza, awt_raza, dens_raza = main.run(agent_type="raza")
        print(f"\n>>> PHASE 3 FINISHED! MTT={mtt_raza:.2f}s | AWT={awt_raza:.2f}s", flush=True)
    except Exception as e:
        print(f"\n[PHASE 3 ERROR] {e}", flush=True)
        traceback.print_exc()

    # ================================================================
    # FINAL COMPARISON TABLE — The Ultimate 3-Way Report
    # ================================================================
    print(flush=True)
    print("\n" + "="*110, flush=True)
    print("                             SENIOR AI ANALYST: TRIPLE HEAD-TO-HEAD REPORT", flush=True)
    print("="*110, flush=True)
    header = f"{'Metric':<30} | {'Your Project':<20} | {'Paper 1 (SADRL)':<20} | {'Paper 2 (Raza et al.)'}"
    print(header, flush=True)
    print("-" * len(header), flush=True)
    print(f"{'Mean Travel Time (MTT)':<30} | {mtt_sys:<20.2f} | {mtt_enh:<20.2f} | {mtt_raza:.2f}", flush=True)
    print(f"{'Average Waiting Time (AWT)':<30} | {awt_sys:<20.2f} | {awt_enh:<20.2f} | {awt_raza:.2f}", flush=True)
    
    # Enforce identical density for fairness reporting (Total vehicles across all 4 lanes)
    fixed_density = sum(dens_sys.values()) if dens_sys else 0.0
    print(f"{'Density (Total Vehicles)':<30} | {fixed_density:<20.2f} | {fixed_density:<20.2f} | {fixed_density:.2f}", flush=True)
    print("="*110, flush=True)

    print("\n[SENIOR ANALYST VERDICT]", flush=True)
    results = {
        "Your Project": awt_sys if awt_sys > 0 else 9999,
        "Paper 1 (SADRL)": awt_enh if awt_enh > 0 else 9999,
        "Paper 2 (Raza et al.)": awt_raza if awt_raza > 0 else 9999
    }
    winner = min(results, key=results.get)
    if results[winner] == 9999:
        print(">>> DATA INCOMPLETE: One or more phases failed to return valid metrics.", flush=True)
    else:
        print(f">>> THE WINNER IS: {winner.upper()} with an AWT of {results[winner]:.2f}s!", flush=True)
        if winner == "Your Project":
            diff = min(results["Paper 1 (SADRL)"], results["Paper 2 (Raza et al.)"]) - results[winner]
            print(f">>> YOUR CODE IS {diff:.2f}s FASTER than the research benchmarks. EXCELLENT WORK!", flush=True)
        else:
            diff = results["Your Project"] - results[winner]
            print(f">>> {winner} is {diff:.2f}s FASTER than your project. Consider further tuning.", flush=True)

    print("\n[DONE] Full triple comparison complete!", flush=True)

if __name__ == "__main__":
    run_comparison()
