import random
import os

def generate():
    print("[INFO] Generating algorithmic random traffic...", flush=True)
    xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<routes>
    <!-- Vehicle Types -->
    <vType id="car" accel="2.5" decel="4.5" length="5" maxSpeed="20" color="1,1,0"/>
    <vType id="bike" accel="3.0" decel="4.5" length="2" maxSpeed="25" color="1,0,0"/>
    <vType id="bus" accel="1.5" decel="4.0" length="10" maxSpeed="15" color="0,1,0"/>
    <vType id="ambulance" vClass="emergency" accel="3.5" decel="5.0" length="5" maxSpeed="30" color="0,0,1"/>

    <!-- Routes -->
    <route id="r_ns" edges="N2C C2S"/>
    <route id="r_sn" edges="S2C C2N"/>
    <route id="r_ew" edges="E2C C2W"/>
    <route id="r_we" edges="W2C C2E"/>
"""
    
    # We will procedurally generate vehicles for 400 steps
    # Weights define the probability distribution of what type of vehicle spawns
    types = ['car', 'bike', 'bus', 'ambulance']
    weights = [80, 10, 8, 2] # 80% cars, 10% bikes, 8% buses, 2% ambulances
    
    # The 4 main directions of the intersection
    routes = ['r_ns', 'r_sn', 'r_ew', 'r_we']
    
    veh_id = 0
    # Create the vehicles sequentially
    for step in range(400):
        # We can spawn between 0 and 3 vehicles per simulation second globally
        num_vehicles_this_step = random.choice([0, 0, 1, 1, 1, 2, 3]) 
        
        for _ in range(num_vehicles_this_step):
            v_type = random.choices(types, weights=weights)[0]
            route = random.choice(routes)
            # Ensure an ambulance is extremely rare practically 
            if v_type == 'ambulance' and random.random() > 0.15: 
                v_type = 'car' # Force it back down to a car 85% of the time, keeping emergencies realistically low
                
            xml_content += f'    <vehicle id="v_{veh_id}" type="{v_type}" route="{route}" depart="{step}" departLane="best"/>\n'
            veh_id += 1

    xml_content += "</routes>\n"
    
    # Write beautifully to the new dynamic file
    with open("dynamic_routes.rou.xml", "w") as f:
        f.write(xml_content)
        
    print(f"[INFO] Successfully injected {veh_id} algorithmic vehicles into dynamic_routes.rou.xml!", flush=True)

if __name__ == "__main__":
    generate()
