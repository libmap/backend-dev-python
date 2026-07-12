# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a Python backend for libmap.org that monitors social media for specific keywords and provides an API to serve the collected data. The system primarily handles Mastodon toots and Twitter tweets containing specific map-related keywords.

## Development Setup

### Prerequisites
```bash
python -m venv venv
. venv/bin/activate
pip install -r requirements.txt
```

### Configuration
Copy `config.template.json` to `config.json` and configure with your API credentials for Twitter and Mastodon.

## Key Commands

### Run Services
- **API Server**: `./runApi.py` - Starts Flask web server on port 5000
- **Live Listener**: `./runListener.py` - Monitors social media streams
  - `./runListener.py` - Mastodon (own instance), fedi.buzz firehose, and Bluesky (default)
  - `./runListener.py --bluesky-only` - Only Bluesky stream
  - `./runListener.py --mastodon-only` - Only own-instance Mastodon stream
  - `./runListener.py --platforms mastodon,fedibuzz,bluesky` - Custom platform selection
  - fedi.buzz (https://fedi.buzz/api/v1/streaming/public) is an unauthenticated Mastodon-compatible firehose aggregated across many instances; posts arriving from multiple streams are deduplicated by ActivityPub `uri` (status `id`s are instance-local)
- **Historical Data**: `./runInit.py` - Fetches old tweets for initialization

### Python Environment
- Activate venv (bash): `. venv/bin/activate`
- Activate venv (fish): `source venv/bin/activate.fish`
- Install dependencies: `pip install -r requirements.txt`

## Architecture

### Core Components

**Entry Points:**
- `runApi.py` - Flask web application entry point
- `runListener.py` - Mastodon streaming listener service
- `runInit.py` - Historical data fetcher using GetOldTweets3

**Core Libraries (`lib/`):**
- `shared.py` - Configuration loading and shared paths
- `TootForest.py` - Data structure for organizing toots/tweets
- `mastodon_auth.py`, `mastodon_base.py` - Mastodon API integration
- `Toot.py` - Individual toot/tweet data model
- `toots_aux.py` - Auxiliary functions for data processing

**API Module (`api/`):**
- `__init__.py` - Flask app factory with authentication middleware
- `modules/toots.py` - Toot/tweet endpoints
- `modules/auth.py` - Authentication decorators
- `modules/log.py` - Logging endpoints

### Data Flow

1. **Live Monitoring**: `runListener.py` connects to Mastodon streaming API, filters content by keywords, saves matching toots to filesystem
2. **Data Processing**: `TootForest` class organizes toots/tweets and generates API JSON files
3. **API Access**: Flask app serves processed data through authenticated endpoints
4. **Historical Data**: `runInit.py` can fetch older tweets to populate initial dataset

### Configuration System

The system uses a JSON configuration file with sections for:
- Authentication tokens (authToken, secretKey)
- Mastodon instance settings (instance_url, client credentials, access token)
- Twitter API credentials
- Fetch settings with different profiles (test, live) containing search keywords and output paths

### Authentication

The Flask app requires token-based authentication via `/authenticate/<token>` before accessing protected endpoints. Sessions persist for 100 days.

### File Structure

- `data/toots/` - Storage for collected social media content
- `log/` - Application logs (listener.log, api.log, init.log)
- Configuration is centralized in `lib/shared.py`

## Development Notes

- No formal test framework detected in codebase
- No linting configuration found
- Uses Python virtual environment for dependency management
- Logging is configured per service with both file and console output
- The system can switch between different monitoring profiles via config