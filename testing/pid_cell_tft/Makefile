CC       = gcc
CXX      = g++
INC      = -I../../esp_idf_sim/include
CFLAGS   = -O2 -Wall -Wextra -Werror -fPIC $(INC)
CXXFLAGS = -O2 -std=c++17 -Wall -Wextra -Werror -fPIC $(INC)
LDFLAGS  = -shared -lpthread -lm
TARGET   = libpid_cell_tft_fw.so

all: $(TARGET)

$(TARGET): pid_cell_tft_test.ino ../../esp_idf_sim/src/arduino_main.cpp ../../esp_idf_sim/src/esp_idf_sim_runtime.c
	$(CC) $(CFLAGS) -c ../../esp_idf_sim/src/esp_idf_sim_runtime.c -o esp_idf_sim_runtime.o
	$(CXX) $(CXXFLAGS) -c ../../esp_idf_sim/src/arduino_main.cpp -o arduino_main.o
	$(CXX) $(CXXFLAGS) -x c++ -c pid_cell_tft_test.ino -o pid_cell_tft_test.o
	$(CXX) pid_cell_tft_test.o arduino_main.o esp_idf_sim_runtime.o $(LDFLAGS) -o $(TARGET)

clean:
	rm -f pid_cell_tft_test.o arduino_main.o esp_idf_sim_runtime.o $(TARGET)

.PHONY: all clean
