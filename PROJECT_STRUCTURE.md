# Project Structure Guide

## Directory Organization

```
ai-counselling/
├── .env.example              # Example environment variables (commit this)
├── .gitignore                # Git ignore rules
├── .git/                      # Git repository
│
├── README.md                  # Main project documentation
├── DEPLOY.md              # Deployment guide (Google Cloud Run)
│
├── Dockerfile                 # Docker configuration for backend
├── Dockerfile.frontend        # Docker configuration for frontend
├── docker-compose.yml         # Docker Compose for local development
├── cloudbuild.frontend.yaml   # Builds the frontend image
├── scripts/deploy.py          # Deploys both parts to Cloud Run
├── vercel.json                # Turns off Vercel deployments
│
├── package.json               # Node.js dependencies
├── package-lock.json          # Locked npm versions
├── tsconfig.json              # TypeScript configuration
├── next.config.ts             # Next.js configuration
├── eslint.config.mjs          # ESLint configuration
├── postcss.config.mjs         # PostCSS configuration
├── next-env.d.ts              # Next.js TypeScript definitions
│
├── requirements.txt           # Python dependencies of the running backend
├── requirements-build.txt     # Adds PyTorch, for converting the models
│
├── src/                       # Next.js/React Frontend
│   ├── middleware.ts          # Next.js middleware
│   ├── app/
│   │   ├── page.tsx           # Home page
│   │   ├── layout.tsx         # Root layout
│   │   ├── globals.css        # Global styles
│   │   ├── favicon.ico        # Favicon
│   │   ├── components/        # React components
│   │   │   ├── Navbar.tsx
│   │   │   ├── Hero.tsx
│   │   │   ├── Footer.tsx
│   │   │   ├── Pricing.tsx
│   │   │   ├── Programs.tsx
│   │   │   ├── ModeToggle.tsx
│   │   │   ├── VoiceCircle.tsx
│   │   │   ├── CTASection.tsx
│   │   │   └── chat/          # Chat components
│   │   │       ├── ChatPane.tsx
│   │   │       ├── ChatComposer.tsx
│   │   │       └── MessageBubble.tsx
│   │   ├── api/               # API routes
│   │   │   └── webhooks/      # Webhook handlers
│   │   │       └── clerk/     # Clerk authentication webhooks
│   │   ├── actions/           # Server actions
│   │   │   └── preferences.ts
│   │   ├── onboarding/        # Onboarding flow
│   │   └── sign-in/           # Authentication pages
│   ├── db/                    # Database utilities
│   │   └── users.ts           # User database functions
│   └── lib/                   # Utility libraries
│       ├── api.ts             # Calls to the Python backend
│       └── mongo.ts           # MongoDB connection
│
├── public/                    # Static assets
│   ├── logo.png
│   ├── heroSunset.png
│   ├── next.svg
│   ├── vercel.svg
│   └── (other assets)
│
├── backend/                   # FastAPI Backend
│   ├── main.py               # Main FastAPI application
│   ├── speech_to_text.py      # Speech-to-text processing
│   ├── process_audio_tone.py  # Audio tone analysis
│   ├── mongodb_fetcher.py     # MongoDB helper functions
│   ├── auth.py                # Clerk session token check
│   ├── usage.py               # Daily caps and data expiry
│   ├── audio_input.py         # Upload limits and decoding
│   └── DSM5.pdf               # Your own copy (not in git); the RAG index is built from it
│

```

## Key Files Explained

### Configuration Files
- **`.env.example`** - Template for environment variables. Copy to `.env` and fill in actual values.
- **`.gitignore`** - Specifies files to exclude from git (credentials, node_modules, etc.)
- **`package.json`** - Node.js project metadata and dependencies
- **`requirements.txt`** - Python package dependencies
- **`tsconfig.json`** - TypeScript compiler configuration
- **`next.config.ts`** - Next.js framework configuration

### Deployment Files
- **`Dockerfile`** - Container definition for Python backend (FastAPI)
- **`Dockerfile.frontend`** - Container definition for Node.js frontend (Next.js)
- **`docker-compose.yml`** - Multi-container orchestration for local development
- **`scripts/deploy.py`** - Deploys the frontend and backend to Cloud Run
- **`cloudbuild.frontend.yaml`** - Builds the frontend image
- **`vercel.json`** - Turns off Vercel deployments

### Documentation
- **`README.md`** - Project overview, features, and quick start
- **`DEPLOY.md`** - Deployment instructions

## Frontend Structure (Next.js)

- **App Router** (`src/app/`) - Page-based routing
- **Components** - Reusable React components with TypeScript
- **Lib** - Utility functions and database helpers
- **API Routes** - RESTful endpoints for backend integration
- **Database Models** - TypeScript utilities for database operations

## Backend Structure (FastAPI)

- **main.py** - Entry point with API endpoints
- **speech_to_text.py** - Speech recognition processing
- **process_audio_tone.py** - Emotional tone analysis from audio
- **mongodb_fetcher.py** - Database query helpers
- **Static Assets** - Pre-computed embeddings and reference documents

## Getting Started

1. **Setup Local Development**
   ```bash
   # Install dependencies
   npm install
   pip install -r requirements-build.txt
   (cd backend && python export_models.py)
   
   # Configure environment
   cp .env.example .env
   # Edit .env with your credentials
   
   # Run development servers
   npm run dev          # Terminal 1: Frontend on :3000
   python backend/main.py  # Terminal 2: Backend on :8000
   ```

2. **Deploy to Production**
   - Run `scripts/deploy.py`, which puts both parts on Google Cloud Run
   - See `DEPLOY.md` for detailed instructions

3. **Contributing**
   - Create a feature branch
   - Submit a pull request

## Important Notes

- The project uses **Clerk** for authentication
- **MongoDB Atlas** for database
- **Google Cloud Run** for hosting
- **FastAPI** serves as the AI processing backend

## What to Delete Before Upload

- ✅ `.env` (actual secrets - keep `.env.example`)
- ✅ `node_modules/` (regenerated from package-lock.json)
- ✅ `.next/` (build output)
- ✅ `__pycache__/` (Python cache)
- ✅ `.venv/` or `venv/` (virtual environment)
- ✅ IDE folders (`.vscode/`, `.idea/`)

All of the above are already in `.gitignore` so they won't be committed.

## What's Important to Commit

- ✅ All source code (src/, backend/)
- ✅ Configuration files (package.json, requirements.txt, etc.)
- ✅ Deployment configs (Dockerfile, docker-compose.yml, vercel.json)
- ✅ `.env.example` (example only, not secrets)
- ✅ `.gitignore` (excludes sensitive files automatically)

---

This structure is now ready for uploading to GitHub and deploying from the main branch!

