# Contributing to Multilingual Speech-to-Text

Thank you for your interest in contributing! This document provides guidelines and information for contributors.

## 📋 Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Development Setup](#development-setup)
- [Making Changes](#making-changes)
- [Submitting Changes](#submitting-changes)
- [Coding Standards](#coding-standards)
- [Testing](#testing)
- [Documentation](#documentation)

## 📜 Code of Conduct

By participating in this project, you agree to maintain a respectful and inclusive environment. Please:

- Use welcoming and inclusive language
- Be respectful of differing viewpoints and experiences
- Accept constructive criticism gracefully
- Focus on what is best for the community
- Show empathy towards other community members

## 🚀 Getting Started

1. **Fork the repository** on GitHub
2. **Clone your fork** locally:
   ```bash
   git clone https://github.com/yourusername/multilingual-stt.git
   cd multilingual-stt
   ```
3. **Add the upstream remote**:
   ```bash
   git remote add upstream https://github.com/originalowner/multilingual-stt.git
   ```

## 💻 Development Setup

### Prerequisites

- Python 3.10 or higher
- Docker and Docker Compose
- A microphone for testing
- Azure Cognitive Services subscription

### Environment Setup

1. **Create a virtual environment**:
   ```bash
   python -m venv .venv
   
   # Windows
   .venv\Scripts\activate
   
   # Linux/macOS
   source .venv/bin/activate
   ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   pip install -r requirements-dev.txt  # If available
   ```

3. **Set up environment variables**:
   ```bash
   cp .env.example .env
   # Edit .env with your Azure credentials
   ```

4. **Start containers**:
   ```bash
   docker-compose up -d
   ```

## ✏️ Making Changes

### Branch Naming

Use descriptive branch names:
- `feature/add-french-support` - New features
- `fix/audio-buffer-overflow` - Bug fixes
- `docs/update-readme` - Documentation updates
- `refactor/simplify-switching-logic` - Code refactoring

### Creating a Branch

```bash
# Sync with upstream
git fetch upstream
git checkout main
git merge upstream/main

# Create your branch
git checkout -b feature/your-feature-name
```

## 📤 Submitting Changes

### Commit Messages

Follow the conventional commits format:

```
type(scope): description

[optional body]

[optional footer]
```

**Types:**
- `feat`: New feature
- `fix`: Bug fix
- `docs`: Documentation changes
- `style`: Formatting, missing semicolons, etc.
- `refactor`: Code restructuring without functionality change
- `test`: Adding or updating tests
- `chore`: Maintenance tasks

**Examples:**
```
feat(lid): add support for French language detection

fix(audio): resolve buffer overflow with high sample rates

docs(readme): add troubleshooting section for Docker issues
```

### Pull Request Process

1. **Update your branch** with the latest upstream changes:
   ```bash
   git fetch upstream
   git rebase upstream/main
   ```

2. **Push your changes**:
   ```bash
   git push origin feature/your-feature-name
   ```

3. **Create a Pull Request** on GitHub with:
   - Clear title describing the change
   - Description of what was changed and why
   - Link to any related issues
   - Screenshots/recordings if applicable

4. **Address review feedback** by pushing additional commits

5. **Squash commits** if requested before merge

## 📏 Coding Standards

### Python Style Guide

We follow [PEP 8](https://pep8.org/) with these additions:

- **Line length**: 100 characters maximum
- **Imports**: Use `isort` for consistent ordering
- **Type hints**: Required for all public functions
- **Docstrings**: Google style for all public functions/classes

### Code Example

```python
def process_audio_frame(
    frame_data: bytes,
    sample_rate: int = 16000,
    *,
    normalize: bool = True,
) -> tuple[bytes, float]:
    """Process a single audio frame for speech recognition.

    Args:
        frame_data: Raw PCM audio data.
        sample_rate: Audio sample rate in Hz.
        normalize: Whether to normalize audio levels.

    Returns:
        A tuple containing:
            - Processed audio data as bytes.
            - Peak amplitude as a float between 0 and 1.

    Raises:
        ValueError: If frame_data is empty or invalid.
    """
    if not frame_data:
        raise ValueError("Frame data cannot be empty")
    
    # Processing logic here
    processed = frame_data
    peak_amplitude = 0.5
    
    return processed, peak_amplitude
```

### Code Quality Tools

Before submitting, run:

```bash
# Format code
black .
isort .

# Check types
mypy continuous_lid_switch_stt.py

# Lint
flake8 .
pylint continuous_lid_switch_stt.py
```

## 🧪 Testing

### Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=html

# Run specific test file
pytest tests/test_audio.py
```

### Writing Tests

- Place tests in the `tests/` directory
- Name test files `test_*.py`
- Use descriptive test names: `test_language_switch_requires_confirmation`

### Test Example

```python
import pytest
from continuous_lid_switch_stt import AudioFormat, SwitchState

class TestAudioFormat:
    def test_frame_bytes_calculation(self):
        fmt = AudioFormat(sample_rate=16000, frame_ms=10)
        # 16000 samples/sec * 0.01 sec * 2 bytes/sample = 320 bytes
        assert fmt.frame_bytes == 320

    def test_invalid_sample_rate_raises_error(self):
        with pytest.raises(ValueError):
            fmt = AudioFormat(sample_rate=0)

class TestSwitchState:
    def test_reset_pending_clears_state(self):
        state = SwitchState(pending_lang="en-US", pending_count=3)
        state.reset_pending()
        assert state.pending_lang is None
        assert state.pending_count == 0
```

## 📚 Documentation

### Updating Documentation

- Update `README.md` for user-facing changes
- Add docstrings for all new public functions/classes
- Include code examples where helpful
- Update configuration tables for new options

### Documentation Style

- Use clear, concise language
- Include code examples
- Provide context and explanations
- Keep formatting consistent

## 🏷️ Issue Labels

When creating issues, use appropriate labels:

- `bug` - Something isn't working
- `enhancement` - New feature request
- `documentation` - Documentation improvements
- `good first issue` - Good for newcomers
- `help wanted` - Extra attention needed
- `question` - Further information requested

## ❓ Questions?

If you have questions about contributing:

1. Check existing issues for similar questions
2. Create a new issue with the `question` label
3. Be specific about what you're trying to accomplish

---

Thank you for contributing! 🎉
