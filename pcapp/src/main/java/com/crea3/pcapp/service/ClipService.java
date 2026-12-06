package com.crea3.pcapp.service;

import com.crea3.pcapp.entity.AlertEntity;
import com.crea3.pcapp.entity.ClipEntity;
import com.crea3.pcapp.entity.DeviceConfigEntity;
import com.crea3.pcapp.repository.ClipRepository;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Deque;
import java.util.Iterator;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/**
 * 事件片段服务：持续缓存最近一段 MJPEG 帧，收到警报后拼接前录 + 后录帧，
 * 以 JPEG 帧序列落盘，并登记索引供页面回放。
 */
@Service
public class ClipService {

    private static final Logger log = LoggerFactory.getLogger(ClipService.class);
    private static final int MAX_FPS = 30;

    private final ClipRepository repository;
    private final ConfigService configService;
    private final String clipDir;
    private final int bufferSeconds;
    private final Object lock = new Object();
    private final Deque<Frame> buffer = new ArrayDeque<>();
    private final List<Recording> recordings = new ArrayList<>();
    private final ExecutorService writer = Executors.newSingleThreadExecutor(
            runnable -> daemon(runnable, "clip-writer"));
    private final ScheduledExecutorService scheduler = Executors.newScheduledThreadPool(
            1, runnable -> daemon(runnable, "clip-scheduler"));

    public ClipService(
            ClipRepository repository,
            ConfigService configService,
            @Value("${app.clip-dir:clips}") String clipDir,
            @Value("${app.clip-buffer-seconds:60}") int bufferSeconds
    ) {
        this.repository = repository;
        this.configService = configService;
        this.clipDir = clipDir;
        this.bufferSeconds = Math.max(1, bufferSeconds);
        this.scheduler.scheduleAtFixedRate(this::sweepRecordings, 1, 1, TimeUnit.SECONDS);
        this.scheduler.scheduleAtFixedRate(this::cleanupExpired, 1, 60, TimeUnit.MINUTES);
    }

    /** 由 MJPEG 缓冲流持续调用；所有帧同时进入环形缓冲与正在录制的片段。 */
    public void onFrame(byte[] jpeg) {
        long now = System.currentTimeMillis();
        List<Recording> completed;
        synchronized (lock) {
            buffer.addLast(new Frame(jpeg, now));
            long cutoff = now - bufferSeconds * 1000L;
            while (!buffer.isEmpty() && buffer.peekFirst().timestamp() < cutoff) {
                buffer.removeFirst();
            }
            for (Recording recording : recordings) {
                recording.offer(jpeg, now);
            }
            completed = collectCompletedLocked(now);
        }
        completed.forEach(this::submitPersist);
    }

    /** 收到警报后立刻开始录制：取环形缓冲中的前录帧，再等待后录帧到齐。 */
    public void onAlert(AlertEntity alert) {
        DeviceConfigEntity config = configService.get();
        int preSeconds = config.getClipPreSeconds();
        int postSeconds = config.getClipPostSeconds();
        long now = System.currentTimeMillis();

        Recording recording;
        synchronized (lock) {
            long from = now - preSeconds * 1000L;
            List<Frame> preFrames = buffer.stream()
                    .filter(frame -> frame.timestamp() >= from)
                    .toList();
            recording = new Recording(
                    alert.getId(),
                    alert.getDeviceId(),
                    alert.getAlertType(),
                    now,
                    now + postSeconds * 1000L,
                    preFrames
            );
            recordings.add(recording);
        }
        log.info("开始录制事件片段：alert={} 前录={}s 后录={}s 已有帧={}",
                alert.getId(), preSeconds, postSeconds, recording.frames.size());

        if (postSeconds <= 0) {
            finish(recording);
        }
    }

    public List<ClipEntity> recent() {
        return repository.findTop100ByOrderByStartedAtDesc();
    }

    public Optional<ClipEntity> find(Long id) {
        return repository.findById(id);
    }

    public byte[] readFrame(ClipEntity clip, int index) throws IOException {
        if (index < 0 || index >= clip.getFrameCount()) {
            throw new IllegalArgumentException("帧序号越界");
        }
        return Files.readAllBytes(Paths.get(clip.getDirectory(), frameName(index)));
    }

    private void finish(Recording recording) {
        synchronized (lock) {
            if (!recordings.remove(recording)) {
                return;
            }
            recording.done = true;
        }
        submitPersist(recording);
    }

    private void sweepRecordings() {
        List<Recording> completed;
        synchronized (lock) {
            completed = collectCompletedLocked(System.currentTimeMillis());
        }
        completed.forEach(this::submitPersist);
    }

    private List<Recording> collectCompletedLocked(long now) {
        List<Recording> completed = new ArrayList<>();
        Iterator<Recording> iterator = recordings.iterator();
        while (iterator.hasNext()) {
            Recording recording = iterator.next();
            if (recording.done || now >= recording.deadline) {
                recording.done = true;
                completed.add(recording);
                iterator.remove();
            }
        }
        return completed;
    }

    private void submitPersist(Recording recording) {
        writer.submit(() -> persist(recording));
    }

    private void persist(Recording recording) {
        if (recording.frames.size() < 2) {
            log.warn("片段帧数不足，跳过保存：alert={} frames={}", recording.alertId, recording.frames.size());
            return;
        }
        try {
            Path directory = Paths.get(clipDir, "clip-" + recording.alertId + "-" + recording.startedAt);
            Files.createDirectories(directory);
            int index = 0;
            for (Frame frame : recording.frames) {
                Files.write(directory.resolve(frameName(index++)), frame.jpeg);
            }

            double fps = estimateFps(recording.frames);
            LocalDateTime startedAt = toLocal(recording.frames.get(0).timestamp);
            LocalDateTime endedAt = toLocal(recording.frames.get(recording.frames.size() - 1).timestamp);
            ClipEntity entity = new ClipEntity(
                    recording.alertId,
                    recording.deviceId,
                    recording.alertType,
                    startedAt,
                    endedAt,
                    recording.frames.size(),
                    fps,
                    directory.toAbsolutePath().toString()
            );
            repository.save(entity);
            log.info("事件片段已保存：alert={} frames={} fps={} dir={}",
                    recording.alertId, recording.frames.size(), String.format("%.1f", fps), directory);
        } catch (IOException | RuntimeException exception) {
            log.error("事件片段保存失败：alert={}", recording.alertId, exception);
        }
    }

    private static double estimateFps(List<Frame> frames) {
        if (frames.size() < 2) {
            return 10.0;
        }
        long durationMillis = frames.get(frames.size() - 1).timestamp - frames.get(0).timestamp;
        if (durationMillis <= 0) {
            return 10.0;
        }
        double fps = (frames.size() - 1) * 1000.0 / durationMillis;
        return Math.min(MAX_FPS, Math.max(1.0, Math.round(fps * 10.0) / 10.0));
    }

    private void cleanupExpired() {
        try {
            int days = configService.get().getClipRetentionDays();
            LocalDateTime cutoff = LocalDateTime.now().minusDays(days);
            List<ClipEntity> expired = repository.findByStartedAtBefore(cutoff);
            for (ClipEntity clip : expired) {
                deleteDirectory(Paths.get(clip.getDirectory()));
                repository.delete(clip);
                log.info("已清理过期片段：id={} dir={}", clip.getId(), clip.getDirectory());
            }
        } catch (Exception exception) {
            log.warn("片段清理失败：{}", exception.getMessage());
        }
    }

    private static void deleteDirectory(Path directory) throws IOException {
        if (!Files.exists(directory)) {
            return;
        }
        try (var paths = Files.walk(directory)) {
            paths.sorted(Comparator.reverseOrder()).forEach(path -> {
                try {
                    Files.deleteIfExists(path);
                } catch (IOException exception) {
                    throw new UncheckedIOException(exception);
                }
            });
        }
    }

    private static String frameName(int index) {
        return String.format("frame_%06d.jpg", index);
    }

    private static LocalDateTime toLocal(long millis) {
        return LocalDateTime.ofInstant(Instant.ofEpochMilli(millis), ZoneId.systemDefault());
    }

    private static Thread daemon(Runnable runnable, String name) {
        Thread thread = new Thread(runnable, name);
        thread.setDaemon(true);
        return thread;
    }

    @PreDestroy
    public void shutdown() {
        scheduler.shutdownNow();
        writer.shutdown();
    }

    private record Frame(byte[] jpeg, long timestamp) {
    }

    private static final class Recording {
        private final Long alertId;
        private final String deviceId;
        private final String alertType;
        private final long startedAt;
        private final long deadline;
        private final List<Frame> frames = new ArrayList<>();
        private boolean done;

        private Recording(Long alertId, String deviceId, String alertType, long startedAt,
                          long deadline, List<Frame> preFrames) {
            this.alertId = alertId;
            this.deviceId = deviceId;
            this.alertType = alertType;
            this.startedAt = startedAt;
            this.deadline = deadline;
            this.frames.addAll(preFrames);
        }

        private void offer(byte[] jpeg, long timestamp) {
            if (done) {
                return;
            }
            if (timestamp <= deadline) {
                frames.add(new Frame(jpeg, timestamp));
            }
            if (timestamp >= deadline) {
                done = true;
            }
        }
    }
}
