import uvicorn

from receptionist.web.app import HOST, PORT, create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host=HOST, port=PORT)
