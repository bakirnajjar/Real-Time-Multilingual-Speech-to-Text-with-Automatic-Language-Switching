# 🎙️ Real-Time Multilingual Speech-to-Text with Automatic Language Switching

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Azure Speech](https://img.shields.io/badge/Azure-Speech%20Services-0078D4.svg)](https://azure.microsoft.com/services/cognitive-services/speech-services/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED.svg)](https://docs.docker.com/compose/)

A real-time speech-to-text system that **automatically detects and switches between languages** (English and Arabic) using Azure Cognitive Services containers. The system uses continuous Language Identification (LID) to seamlessly route audio to the appropriate Speech-to-Text (STT) container.

## ✨ Features

- **🔄 Automatic Language Switching**: Seamlessly switches between English and Arabic based on detected speech
- **⚡ Real-Time Processing**: Low-latency transcription with configurable delay buffers
- **🎯 Continuous LID**: Persistent language identification throughout the conversation
- **🔌 Container-Based**: Runs locally using Azure Speech containers (no cloud latency)
- **📝 Partial Transcriptions**: See words as they're being spoken
- **🛡️ Overlap Injection**: Prevents word loss at language boundaries

## 🏗️ Architecture

```
┌─────────────────┐
│   Microphone    │
└────────┬────────┘
         │ Audio Stream (16kHz, 16-bit, mono)
         │
         ├──────────────────────────────────────┐
         │                                      │
         ▼                                      ▼
┌─────────────────┐                   ┌─────────────────┐
│  LID Container  │                   │  Delay Buffer   │
│   (Immediate)   │                   │   (700ms)       │
└────────┬────────┘                   └────────┬────────┘
         │                                      │
         │ Language Events                      │
         │ (en-US / ar-AE)                     │
         │                                      │
         ▼                                      ▼
┌─────────────────────────────────────────────────────┐
│              Language Switch Manager                 │
│  ┌─────────────┐    Switch    ┌─────────────┐      │
│  │ EN-US STT   │◄────────────►│ AR-AE STT   │      │
│  │ Container   │              │ Container   │      │
│  └─────────────┘              └─────────────┘      │
└─────────────────────────────────────────────────────┘
                        │
                        ▼
              ┌─────────────────┐
              │  Transcription  │
              │     Output      │
              └─────────────────┘
```

### How It Works

1. **Audio Capture**: Microphone audio is captured at 16kHz, 16-bit mono
2. **Dual Streaming**: Audio is sent simultaneously to:
   - **LID Container** (immediately) for language detection
   - **Delay Buffer** (configurable, default 700ms) for STT processing
3. **Language Detection**: LID identifies the spoken language and emits events
4. **Smart Switching**: When a language change is confirmed (multiple consecutive detections), the system:
   - Completes current STT recognition up to the switch point
   - Injects overlap audio to prevent word loss
   - Starts the appropriate language STT container
5. **Continuous Output**: Transcriptions are displayed in real-time with language tags

## 📋 Prerequisites

- **Python 3.10+**
- **Docker** with Docker Compose
- **Microphone** access
- **Azure Cognitive Services** subscription (for container billing)

## 🚀 Quick Start

### 1. Clone the Repository

```bash
git clone https://github.com/yourusername/multilingual-stt.git
cd multilingual-stt
```

### 2. Set Up Azure Credentials

Create a `.env` file from the example:

```bash
cp .env.example .env
```

Edit `.env` with your Azure credentials:

```env
# Azure Speech Services (for STT containers)
SPEECH_KEY=your_speech_services_api_key
SPEECH_BILLING=https://your-region.api.cognitive.microsoft.com/

# Azure LID Service (can be same or different subscription)
LID_KEY=your_lid_api_key
LID_BILLING=https://your-lid-region.cognitiveservices.azure.com/
```

### 3. Start the Containers

```bash
docker-compose up -d
```

This starts three containers:
- **Arabic STT** on port 5000
- **English STT** on port 5001
- **Language Detection** on port 5002

### 4. Install Python Dependencies

```bash
# Create virtual environment (recommended)
python -m venv .venv

# Activate virtual environment
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 5. Run the Application

```bash
python continuous_lid_switch_stt.py
```

## ⚙️ Configuration

### Command-Line Options

| Option | Default | Description |
|--------|---------|-------------|
| `--lid` | `http://localhost:5002` | LID container URL |
| `--stt-en` | `http://localhost:5001` | English STT container URL |
| `--stt-ar` | `http://localhost:5000` | Arabic STT container URL |
| `--delay-ms` | `700` | STT delay buffer (ms) |
| `--overlap-ms` | `300` | Overlap audio on switch (ms) |
| `--min-lid-ms` | `300` | Minimum LID segment duration (ms) |
| `--switch-confirmations` | `2` | Required confirmations before switching |
| `--candidates` | `en-US,ar-AE` | Comma-separated language codes |
| `--device` | System default | Audio input device index |
| `--rate` | `16000` | Audio sample rate (Hz) |
| `--no-partials` | `false` | Disable partial transcriptions |
| `--debug` | `false` | Enable debug logging |

### Examples

**Lower latency (faster but may miss some boundaries):**
```bash
python continuous_lid_switch_stt.py --delay-ms 500 --overlap-ms 200
```

**More stable switching (fewer false switches):**
```bash
python continuous_lid_switch_stt.py --switch-confirmations 3 --min-lid-ms 500
```

**Use specific audio device:**
```bash
# List available devices
python -c "import sounddevice as sd; print(sd.query_devices())"

# Use device index 2
python continuous_lid_switch_stt.py --device 2
```

**Debug mode:**
```bash
python continuous_lid_switch_stt.py --debug
```

## 🐳 Docker Container Details

### Container Images

| Container | Image | Purpose |
|-----------|-------|---------|
| `stt_ar` | `mcr.microsoft.com/azure-cognitive-services/speechservices/speech-to-text:5.1.0-amd64-ar-ae` | Arabic Speech-to-Text |
| `stt_en` | `mcr.microsoft.com/azure-cognitive-services/speechservices/speech-to-text:5.1.0-amd64-en-us` | English Speech-to-Text |
| `lid` | `mcr.microsoft.com/azure-cognitive-services/speechservices/language-detection:1.18.0-amd64-preview` | Language Identification |

### Resource Requirements

| Container | Memory | CPUs |
|-----------|--------|------|
| STT (each) | 8 GB | 4 |
| LID | 2 GB | 2 |

**Total minimum requirements: ~18 GB RAM, 10 CPU cores**

### Manual Container Commands

If you prefer to run containers individually:

```bash
# Arabic STT
docker run --rm -it -p 5000:5000 --memory 8g --cpus 4 \
  mcr.microsoft.com/azure-cognitive-services/speechservices/speech-to-text:5.1.0-amd64-ar-ae \
  Eula=accept \
  Billing=$SPEECH_BILLING \
  ApiKey=$SPEECH_KEY

# English STT
docker run --rm -it -p 5001:5000 --memory 8g --cpus 4 \
  mcr.microsoft.com/azure-cognitive-services/speechservices/speech-to-text:5.1.0-amd64-en-us \
  Eula=accept \
  Billing=$SPEECH_BILLING \
  ApiKey=$SPEECH_KEY

# Language Detection
docker run --rm -it -p 5002:5003 --memory 2g --cpus 2 \
  mcr.microsoft.com/azure-cognitive-services/speechservices/language-detection:1.18.0-amd64-preview \
  Eula=accept \
  Billing=$LID_BILLING \
  ApiKey=$LID_KEY
```

## 📁 Project Structure

```
multilingual-stt/
├── continuous_lid_switch_stt.py  # Main application
├── docker-compose.yml            # Container orchestration
├── requirements.txt              # Python dependencies
├── .env.example                  # Environment template
├── .gitignore                    # Git ignore rules
├── LICENSE                       # MIT License
├── CONTRIBUTING.md               # Contribution guidelines
└── README.md                     # This file
```

## 🔧 Troubleshooting

### Common Issues

**1. "Connection refused" errors**
```bash
# Ensure containers are running:
docker-compose ps

# Check container logs:
docker-compose logs -f
```

**2. No audio input detected**
```bash
# List available audio devices
python -c "import sounddevice as sd; print(sd.query_devices())"

# Check if your microphone is the default
# Use --device flag to specify a different device
```

**3. High latency or delayed transcription**
```bash
# Reduce delay buffer (trade-off: may cause more switching errors)
python continuous_lid_switch_stt.py --delay-ms 400
```

**4. Too many false language switches**
```bash
# Increase confirmations required
python continuous_lid_switch_stt.py --switch-confirmations 3 --min-lid-ms 500
```

**5. Container billing/authentication errors**
```
Verify your Azure credentials in .env file
Ensure Billing URL matches your Azure resource region
```

### Debug Mode

Enable debug logging for detailed diagnostics:
```bash
python continuous_lid_switch_stt.py --debug
```

## 🌍 Adding More Languages

To add support for additional languages:

1. **Add STT Container** to `docker-compose.yml`:
```yaml
stt_fr:
  image: mcr.microsoft.com/azure-cognitive-services/speechservices/speech-to-text:5.1.0-amd64-fr-fr
  environment:
    - Eula=accept
    - Billing=${SPEECH_BILLING}
    - ApiKey=${SPEECH_KEY}
  ports:
    - "5003:5000"
```

2. **Update the script** to include the new language in `--candidates`:
```bash
python continuous_lid_switch_stt.py --candidates "en-US,ar-AE,fr-FR"
```

3. **Modify `SwitchingSttManager`** to handle the new language routing.

## 📊 Performance Tuning

### Recommended Settings by Use Case

| Use Case | delay-ms | overlap-ms | switch-confirmations |
|----------|----------|------------|---------------------|
| Real-time (fast) | 400 | 150 | 1 |
| Balanced | 700 | 300 | 2 |
| Stable (accurate) | 1000 | 400 | 3 |

### Memory Optimization

If running on limited hardware:
- Reduce container memory allocation in `docker-compose.yml`
- Use `--no-partials` to reduce processing overhead
- Increase `--frame-ms` to reduce callback frequency

## 📝 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🤝 Contributing

Contributions are welcome! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## 🙏 Acknowledgments

- [Azure Cognitive Services](https://azure.microsoft.com/services/cognitive-services/) for Speech APIs
- [sounddevice](https://python-sounddevice.readthedocs.io/) for audio capture

## 📞 Support

- **Issues**: [GitHub Issues](https://github.com/yourusername/multilingual-stt/issues)
- **Azure Speech**: [Microsoft Q&A](https://docs.microsoft.com/answers/topics/azure-speech.html)

---

**Made with ❤️ for multilingual speech recognition**
