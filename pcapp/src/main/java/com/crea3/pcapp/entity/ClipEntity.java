package com.crea3.pcapp.entity;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import java.time.LocalDateTime;

/** 事件片段索引：磁盘上保存一帧帧 JPEG，本表记录片段元数据。 */
@Entity
@Table(name = "clips")
public class ClipEntity {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "alert_id")
    private Long alertId;

    @Column(name = "device_id", nullable = false, length = 64)
    private String deviceId;

    @Column(name = "alert_type", nullable = false, length = 32)
    private String alertType;

    @Column(name = "started_at", nullable = false)
    private LocalDateTime startedAt;

    @Column(name = "ended_at", nullable = false)
    private LocalDateTime endedAt;

    @Column(name = "frame_count", nullable = false)
    private int frameCount;

    @Column(nullable = false)
    private double fps;

    @Column(nullable = false, length = 255)
    private String directory;

    @Column(name = "created_at", nullable = false)
    private LocalDateTime createdAt;

    protected ClipEntity() {
    }

    public ClipEntity(Long alertId, String deviceId, String alertType, LocalDateTime startedAt,
                      LocalDateTime endedAt, int frameCount, double fps, String directory) {
        this.alertId = alertId;
        this.deviceId = deviceId;
        this.alertType = alertType;
        this.startedAt = startedAt;
        this.endedAt = endedAt;
        this.frameCount = frameCount;
        this.fps = fps;
        this.directory = directory;
        this.createdAt = LocalDateTime.now();
    }

    public Long getId() {
        return id;
    }

    public Long getAlertId() {
        return alertId;
    }

    public String getDeviceId() {
        return deviceId;
    }

    public String getAlertType() {
        return alertType;
    }

    public LocalDateTime getStartedAt() {
        return startedAt;
    }

    public LocalDateTime getEndedAt() {
        return endedAt;
    }

    public int getFrameCount() {
        return frameCount;
    }

    public double getFps() {
        return fps;
    }

    public String getDirectory() {
        return directory;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }
}
