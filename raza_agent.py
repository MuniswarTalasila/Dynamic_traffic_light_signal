import time

class RazaDecisionAgent:
    """
    Implementation of Algorithm 1 from Raza et al. (Paper 2):
    Adaptive Traffic Light Control with Starvation Prevention and Tie-Breaker.
    """
    def __init__(self, lanes=["N", "E", "S", "W"], gdc_threshold=3):
        self.lanes = lanes
        self.gdc_map = {lane: 0 for lane in lanes}
        self.gdc_threshold = gdc_threshold
        
        # Priority Weights as per Paper 2: Left=3, Right=2, Through=1
        # Since currently ROIs are per-direction, we assume a blended weight of 1.5
        # or we can assign different weights if we know the specific lane mapping.
        # For this implementation, we use a default priority of 1 for all if not specified.
        self.lane_priorities = {lane: 1 for lane in lanes} 
        
        self.current_phase = None
        self.phase_timer = 0
        self.state = "IDLE"
        self.emergency_cooldown = 0
        
        # State encoding mapping for adaptive green times (scaled for simulation)
        # Paper: High=120, Moderate=60, Low=40
        # Scaled (0.2x): High=24s, Moderate=12s, Low=8s
        self.timing_config = {
            "HIGH": 24,
            "MODERATE": 12,
            "LOW": 8
        }
        
    def decide(self, densities, emergency=[]):
        """
        Main decision logic corresponding to Steps 2-5 of Algorithm 1.
        Added emergency handling to ensure simulation safety.
        """
        # 1. EMERGENCY PRIORITY (Paper matches this with general priority, but for Safety we keep it high)
        if emergency and self.emergency_cooldown <= 0:
            chosen = max(set(emergency), key=emergency.count)
            self.gdc_map[chosen] = 0
            self.emergency_cooldown = 50
            return chosen, 10, "Raza Emergency Override" # 10 steps for emergency

        if self.emergency_cooldown > 0:
            self.emergency_cooldown -= 1

        # Step 2: Starvation Check (GDC logic)
        starved_lane = None
        for lane in self.lanes:
            if self.gdc_map[lane] > self.gdc_threshold and densities.get(lane, 0) > 0:
                starved_lane = lane
                break
        
        # Step 3: Lane Prioritization
        if starved_lane:
            selected_lane = starved_lane
            reason = f"Raza Starvation Override (GDC={self.gdc_map[lane]})"
        else:
            # Calculate weighted traffic density
            # weighted_density = traffic_density * priority_weight
            weighted_densities = {}
            for lane in self.lanes:
                weighted_densities[lane] = densities.get(lane, 0) * self.lane_priorities[lane]
            
            # Find lane with highest weighted density
            selected_lane = max(weighted_densities, key=weighted_densities.get)
            reason = f"Raza Density Logic: {weighted_densities[selected_lane]:.2f}"

        # Step 4: Adaptive Green Time Allocation
        density_val = densities.get(selected_lane, 0)
        if density_val > 15: # Arbitrary "High" threshold for simulation
            green_time = self.timing_config["HIGH"]
            state_label = "HIGH_DENSITY"
        elif density_val > 5:
            green_time = self.timing_config["MODERATE"]
            state_label = "MODERATE_DENSITY"
        else:
            green_time = self.timing_config["LOW"]
            state_label = "LOW_DENSITY"
            
        # Step 5: GDC Update
        for lane in self.lanes:
            if lane == selected_lane:
                self.gdc_map[lane] = 0
            else:
                self.gdc_map[lane] += 1
                
        return selected_lane, green_time, f"{state_label} | {reason}"
