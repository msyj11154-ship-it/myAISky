# myAISky · 1교시

VS Code에서 myAISky 폴더를 열고, 폴더 신뢰 여부를 물으면 소스를 확인한 뒤 결정합니다. Windows PowerShell 터미널에서 실행하세요.

    py -m pip install -r requirements.txt
    py -m uvicorn app:app --reload

브라우저: http://127.0.0.1:8000/
날씨 API: http://127.0.0.1:8000/api/weather

`py`가 없으면 `python`을 사용하세요. 외부 날씨 조회에는 인터넷 연결이 필요하며 API 키는 필요하지 않습니다. SQLite와 Slack은 후속 실습입니다.
