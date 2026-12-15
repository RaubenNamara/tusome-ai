from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import speech
from ..models import User
from ..security import current_user

router = APIRouter(prefix="/api/speech", tags=["speech"])


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=speech.MAX_CHARS)
    voice: str = speech.DEFAULT_VOICE


@router.get("/voices")
def voices(_: User = Depends(current_user)):
    return [{"id": k, "label": v[1]} for k, v in speech.VOICES.items()]


@router.post("")
def speak(body: SpeakIn, _: User = Depends(current_user)):
    # Plain `def`: FastAPI runs it in a worker thread, so synthesis
    # does not block other requests.
    try:
        return speech.synthesize(body.text, body.voice)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))


@router.get("/{key}.wav")
def audio(key: str):
    # No token here: an <audio> element cannot send one. The key is an HMAC
    # of the text with the server secret, so it cannot be guessed.
    path = speech.audio_path(key)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})
