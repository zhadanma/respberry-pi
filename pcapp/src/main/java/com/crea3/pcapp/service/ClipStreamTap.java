package com.crea3.pcapp.service;

import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

/**
 * 持续拉取监控端 MJPEG 流，把 JPEG 帧交给 ClipService 做环形缓冲。
 * 独立于浏览器预览，因此即使没人看预览也能录制前录片段。
 */
@Component
public class ClipStreamTap {

    private static final Logger log = LoggerFactory.getLogger(ClipStreamTap.class);

    private final ClipService clipService;
    private final String monitorBaseUrl;
    private final String apiToken;
    private final HttpClient httpClient = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(5))
            .build();

    private volatile boolean running = true;
    private volatile InputStream currentStream;
    private Thread thread;
    private int failures;

    public ClipStreamTap(
            ClipService clipService,
            @Value("${monitor.base-url}") String monitorBaseUrl,
            @Value("${app.api-token}") String apiToken
    ) {
        this.clipService = clipService;
        this.monitorBaseUrl = monitorBaseUrl.replaceAll("/+$", "");
        this.apiToken = apiToken;
    }

    @PostConstruct
    public void start() {
        thread = new Thread(this::loop, "clip-stream-tap");
        thread.setDaemon(true);
        thread.start();
    }

    private void loop() {
        while (running) {
            try {
                HttpRequest request = HttpRequest.newBuilder(URI.create(monitorBaseUrl + "/stream/video"))
                        .header("X-Auth-Token", apiToken)
                        .timeout(Duration.ofSeconds(10))
                        .GET()
                        .build();
                HttpResponse<InputStream> response = httpClient.send(request, HttpResponse.BodyHandlers.ofInputStream());
                if (response.statusCode() != 200) {
                    response.body().close();
                    throw new IOException("HTTP " + response.statusCode());
                }
                if (failures > 0) {
                    log.info("片段缓冲流已恢复（此前失败 {} 次）", failures);
                    failures = 0;
                }
                log.info("片段缓冲流已连接：{}", monitorBaseUrl);
                try (InputStream stream = response.body()) {
                    currentStream = stream;
                    parse(stream);
                } finally {
                    currentStream = null;
                }
            } catch (InterruptedException exception) {
                Thread.currentThread().interrupt();
                return;
            } catch (Exception exception) {
                failures += 1;
                if (failures == 1 || failures % 12 == 0) {
                    log.warn("片段缓冲流断开（第 {} 次）：{}", failures, exception.getMessage());
                }
                sleep(5000);
            }
        }
    }

    private void parse(InputStream stream) throws IOException {
        byte[] chunk = new byte[8192];
        ByteArrayOutputStream frame = null;
        int previous = -1;
        int read;
        while (running && (read = stream.read(chunk)) != -1) {
            for (int i = 0; i < read; i++) {
                int value = chunk[i] & 0xFF;
                if (frame == null) {
                    if (previous == 0xFF && value == 0xD8) {
                        frame = new ByteArrayOutputStream();
                        frame.write(0xFF);
                        frame.write(0xD8);
                    }
                } else {
                    frame.write(value);
                    if (previous == 0xFF && value == 0xD9) {
                        clipService.onFrame(frame.toByteArray());
                        frame = null;
                    }
                }
                previous = value;
            }
        }
    }

    private void sleep(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException exception) {
            Thread.currentThread().interrupt();
            running = false;
        }
    }

    @PreDestroy
    public void stop() {
        running = false;
        InputStream stream = currentStream;
        if (stream != null) {
            try {
                stream.close();
            } catch (IOException ignored) {
                // 关闭失败时守护线程随进程退出
            }
        }
        if (thread != null) {
            thread.interrupt();
        }
    }
}
