“Architecture Summary” (put this in README or resume)

NeuralSpine is deployed as a hybrid AWS-local system where EC2 handles deterministic execution and LLM inference, S3 stores immutable repair history, Lambda exposes a serverless debugging API, DynamoDB captures mutation-level learning signals, and CloudWatch provides system-level observability of autonomous repair performance.

🧾 4. Resume Bullet Points (copy-paste ready)

Use these directly:

🔹 Project: NeuralSpine Framework (AWS-Integrated Autonomous Debugging System)
Deployed autonomous debugging and code generation framework on Amazon EC2 with EBS-backed model storage for local LLM inference
Built serverless debugging API using AWS Lambda and API Gateway enabling remote repair of broken Python scripts via HTTP requests
Implemented immutable versioned audit system using Amazon S3 to store all AI-generated patches and execution traces
Modeled AI repair cycles as structured event logs in DynamoDB, enabling scalable mutation tracking and cross-session learning
Designed observability dashboard in CloudWatch to monitor repair success rate, reward signals, and system performance metrics
Architected hybrid local-cloud system separating deterministic execution (EC2) from event storage (S3/DynamoDB) and monitoring (CloudWatch)