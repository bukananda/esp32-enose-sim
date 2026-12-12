CC       = gcc
CXX      = g++
INC      = -I../../esp_idf_sim/include
CFLAGS   = -O2 -Wall -Wextra -Werror -fPIC $(INC)
CXXFLAGS = -O2 -Wall -Wextra -Werror -fPIC $(INC)
LDFLAGS  = -shared -lpthread
TARGET   = libblink_fw.so

all: $(TARGET)

$(TARGET): blink.ino ../../esp_idf_sim/src/arduino_main.cpp ../../esp_idf_sim/src/esp_idf_sim_runtime.c
	$(CC) $(CFLAGS) -c ../../esp_idf_sim/src/esp_idf_sim_runtime.c -o esp_idf_sim_runtime.o
	$(CXX) $(CXXFLAGS) -c ../../esp_idf_sim/src/arduino_main.cpp -o arduino_main.o
	$(CXX) $(CXXFLAGS) -x c++ -c blink.ino -o blink.o
	$(CXX) blink.o arduino_main.o esp_idf_sim_runtime.o $(LDFLAGS) -o $(TARGET)

clean:
	rm -f blink.o arduino_main.o esp_idf_sim_runtime.o $(TARGET)

.PHONY: all clean
