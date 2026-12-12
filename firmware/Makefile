CC       = gcc
CXX      = g++
CFLAGS   = -O2 -Wall -Wextra -Werror -fPIC -I../esp_idf_sim/include
CXXFLAGS = -O2 -std=c++17 -Wall -Wextra -Werror -fPIC -I../esp_idf_sim/include
LDFLAGS  = -shared -lpthread -lm

INO_SRC      = milk_enose.ino
CPP_SRCS     = sensor.cpp actuator.cpp ui_panel.cpp gas_features.cpp fallback_model.cpp web_client.cpp offline_queue.cpp fsm.cpp
ARDUINO_SRC  = ../esp_idf_sim/src/arduino_main.cpp
RUNTIME_SRC  = ../esp_idf_sim/src/esp_idf_sim_runtime.c

OBJS = milk_enose.o $(CPP_SRCS:.cpp=.o) arduino_main.o esp_idf_sim_runtime.o
TARGET = libesp32_fw.so

all: $(TARGET)

$(TARGET): $(OBJS)
	$(CXX) $(OBJS) $(LDFLAGS) -o $@

milk_enose.o: $(INO_SRC) board_pins.h
	$(CXX) $(CXXFLAGS) -x c++ -c $(INO_SRC) -o $@

arduino_main.o: $(ARDUINO_SRC)
	$(CXX) $(CXXFLAGS) -c $(ARDUINO_SRC) -o $@

esp_idf_sim_runtime.o: $(RUNTIME_SRC)
	$(CC) $(CFLAGS) -c $(RUNTIME_SRC) -o $@

%.o: %.cpp board_pins.h
	$(CXX) $(CXXFLAGS) -c $< -o $@

clean:
	rm -f $(OBJS) $(TARGET) *.o

.PHONY: all clean
