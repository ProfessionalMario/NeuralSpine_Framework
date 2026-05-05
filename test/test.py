"""
Demo target script — intentionally broken for NeuralSpine to detect and heal.

Bug: time_delta = 0 causes ZeroDivisionError inside calculate_velocity().
The surgeon will capture this crash, build a prompt, and (if an LLM is
connected) apply a fix automatically.
"""


def calculate_velocity(coords, time_delta):
    return [c / time_delta for c in coords]


def main():
    coords = [10, 20, 30]
    time_delta = 0          # ← Bug: ZeroDivisionError

    velocities = calculate_velocity(coords, time_delta)
    final_result = sum(velocities)
    print(f"Velocities : {velocities}")
    print(f"Final result: {final_result}")


if __name__ == "__main__":
    main()
