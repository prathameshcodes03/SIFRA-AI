# SIFRA AI — Intelligent AI Fitness Coach

**An AI-powered fitness coaching platform combining real-time computer vision, machine learning, and conversational voice AI to help users exercise with better form.**

SIFRA AI transforms a regular webcam into an intelligent workout companion. It analyzes exercise movements, evaluates form, tracks repetitions and workout progress, and provides conversational coaching through a real-time AI voice agent.

---

## Overview

Most fitness applications rely on pre-recorded workout videos or basic repetition counters. They provide limited feedback about whether a user is performing an exercise correctly.

SIFRA AI addresses this by combining browser-based pose estimation, machine-learning-based form classification, backend workout tracking, and real-time voice interaction.

The platform currently focuses on exercises such as squats, push-ups, and planks.

### Key Features

- **Real-time Pose Estimation:** Detects body landmarks using MediaPipe.
- **Exercise Analysis:** Extracts geometric and movement-related features from pose landmarks.
- **ML-Based Form Classification:** Uses trained machine-learning models to assess exercise technique.
- **Repetition Tracking:** Tracks exercise progress through movement analysis.
- **AI Voice Coach:** Provides conversational workout assistance using LiveKit.
- **Personalized Workout Guidance:** Retrieves authenticated workout plans through MCP tools.
- **Workout Tracking:** Stores workout progress and supports historical tracking.
- **Dashboard Analytics:** Displays workout statistics and timezone-aware activity streaks.
- **Authentication:** Supports OTP email verification and JWT-based sessions.

---

## System Architecture

SIFRA AI uses a multi-service architecture, separating frontend interaction, backend business logic, machine-learning inference, and voice-agent orchestration.

| Component | Technology | Responsibility |
|---|---|---|
| Frontend | React 19, Vite | User interface, camera integration and workout experience |
| Backend | Node.js, Express.js | Authentication, APIs, workout management and service integration |
| Database | PostgreSQL, Prisma | Persistent user and workout data |
| Pose Estimation | MediaPipe | Real-time body landmark detection |
| ML Services | Python, FastAPI | Exercise form inference |
| Video Inference | PyTorch | Dedicated video-based inference pipeline |
| Voice Infrastructure | LiveKit | Real-time voice sessions |
| Speech-to-Text | Vaaya | Converts user speech into text |
| LLM | Vaaya | Conversational reasoning and coaching |
| Text-to-Speech | ElevenLabs | Generates spoken responses |
| Agent Integration | MCP | Controlled access to workout-related backend tools |

### Architecture Overview

```text
                    USER
                     |
                     v
             React Frontend
                     |
          +----------+----------+
          |                     |
          v                     v
    Camera / Pose          Live Voice Coach
    Estimation                  |
          |                     v
          v                  LiveKit
    Feature Extraction          |
          |                     v
          v                Python Agent
    Express Backend             |
          |              +------+------+
          |              |      |      |
          v              v      v      v
      PostgreSQL       Vaaya  MCP   ElevenLabs
          |             STT   Tools     TTS
          |
          v
      Workout Data

          Express Backend
                |
                v
          FastAPI ML Service
                |
                v
        Exercise Classification
```

The LiveKit worker runs separately from the HTTP application. LiveKit Cloud provides the real-time communication infrastructure, while the Python worker handles agent orchestration and provider integration.

---

## AI and Computer Vision

SIFRA uses computer vision to analyze exercise movements instead of relying exclusively on manually entered workout statistics.

### 1. Pose Estimation

MediaPipe detects body landmarks from the user's webcam feed.

These landmarks provide positional information used for movement analysis.

### 2. Feature Extraction

The pose-processing pipeline derives movement-related features, including:

- Joint angles.
- Body alignment.
- Landmark visibility.
- Movement characteristics.
- Exercise-specific geometric features.

### 3. Machine Learning

Extracted features are processed through dedicated exercise-analysis pipelines.

The project maintains separate exercise-specific model implementations rather than assuming that one classifier works equally well for every exercise.

### 4. Video-Based Inference

SIFRA also includes a dedicated PyTorch video-inference service for sequence-based exercise analysis.

This separates video-based movement understanding from the browser's real-time pose-processing pipeline.

---

## AI Voice Coach

SIFRA includes a real-time conversational voice coach built using LiveKit and a Python agent.

Unlike a simple text-to-speech notification system, the voice coach supports multi-turn interaction and contextual workout assistance.

### Voice Architecture

| Technology | Purpose |
|---|---|
| LiveKit | Real-time voice communication |
| Vaaya STT | Speech recognition |
| Vaaya LLM | Conversational intelligence |
| ElevenLabs | Speech generation |
| MCP | Controlled backend tool access |

### Capabilities

- Contextual greetings based on the user's actual workout plan.
- Conversational workout guidance.
- Natural multi-turn conversations.
- Context-aware exercise motivation.
- Workout-status verification.
- Honest reporting of partial and completed workouts.
- Current date and time through a trusted runtime tool.
- Voice session usage diagnostics.

### Context-Aware Coaching

The agent uses available workout information rather than inventing progress.

For example, it can:

- Guide the user through the next exercise.
- Encourage the user during a set.
- Respond to a form issue identified by the assessment system.
- Congratulate the user after stored workout status confirms completion.

The agent's workout MCP permissions are read-only. It can retrieve workout information and suggest plans, but it cannot independently save or modify a user's workout plan.

### Privacy and Session Handling

- Microphone permission is requested only after the user explicitly starts voice interaction.
- Camera-based exercise assessment remains independent of voice availability.
- Duplicate voice sessions are guarded against.
- Microphone tracks are stopped during session teardown.
- Transcript events are deduplicated using LiveKit segment identifiers.
- Usage diagnostics aggregate available provider metrics without storing complete conversation transcripts.

---

## Backend and Security

The Express backend acts as the central application API and coordinates communication between the frontend, database, ML services and voice infrastructure.

### Implemented Features

- OTP-based email verification.
- JWT-based authentication.
- Protected application routes.
- Workout plan and workout-history APIs.
- ML service integration.
- LiveKit voice-token generation.
- Controlled agent access through authenticated MCP integration.

### Security Considerations

- Agent access is restricted to read-only workout operations.
- Sensitive provider credentials are kept server-side.
- Voice-agent access uses authenticated backend integration.
- ML service communication uses configured service authentication.
- Provider usage diagnostics avoid logging private transcript content.

---

## Testing and Quality Assurance

SIFRA uses automated tests across its frontend and voice-agent components.

### Latest Reported Test Results

| Component | Result |
|---|---:|
| Voice Agent | 89 passed |
| Frontend | 392 passed |
| Frontend Production Build | Successful |
| Frontend Lint | Successful |

Backend and ML services were not modified during the latest voice-only integration and therefore were not rerun as part of that change.

**Testing Note:** These are automated test results. Physical microphone testing, live provider-backed conversations, and final end-to-end production validation remain outstanding.

---

## Repository Structure

```text
SIFRA-AI/
│
├── Frontend/
│   ├── src/
│   ├── tests/
│   └── package.json
│
├── Backend/
│   ├── src/
│   └── package.json
│
├── ml-model/
│   ├── api/
│   └── ...
│
├── services/
│   └── sifra-agent/
│       ├── app/
│       │   ├── agent/
│       │   └── voice/
│       ├── tests/
│       └── README.md
│
├── render.yaml
└── README.md
```

Individual service directories contain their own dependencies, configuration and execution instructions.

---

## Current Development Status

| Area | Status |
|---|---|
| React Frontend | Implemented |
| Express Backend | Implemented |
| Authentication | Implemented |
| Workout Management | Implemented |
| Pose Estimation | Implemented |
| Exercise ML Pipelines | Implemented |
| Live Voice Coach | Implemented |
| MCP Integration | Implemented |
| Usage Diagnostics | Implemented |
| Automated Voice Tests | Passing |
| Frontend Tests | Passing |
| Physical Voice Testing | Pending |
| Latest Voice Changes Deployment | Pending |

The latest voice-agent integration and frontend cleanup have passed their reported automated tests. However, the updated changes still require deployment and physical/provider-backed validation.

---

## Future Improvements

- Broader participant-based exercise datasets.
- Additional real-world webcam validation.
- Improved cross-user exercise classification.
- Automatic workout-completion event integration.
- Voice-session monitoring dashboard.
- Expanded exercise coverage.
- More comprehensive end-to-end testing.

---

## Tech Stack

**Frontend:** React.js, JavaScript, Vite, CSS

**Backend:** Node.js, Express.js

**Database:** PostgreSQL, Prisma

**AI / ML:** Python, FastAPI, MediaPipe, PyTorch, Machine Learning

**Voice AI:** LiveKit, Vaaya, ElevenLabs, MCP

**Development & Deployment:** Git, GitHub, Render

---

## Project Links

**Developer:** [Prathamesh Palekar](https://github.com/prathameshcodes03)

**Repository:** [SIFRA-AI](https://github.com/prathameshcodes03/SIFRA-AI)

---

*SIFRA AI — Train smarter. Move better. Get stronger.*
