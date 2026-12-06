package com.crea3.pcapp.repository;

import com.crea3.pcapp.entity.ClipEntity;
import org.springframework.data.jpa.repository.JpaRepository;

import java.time.LocalDateTime;
import java.util.List;

public interface ClipRepository extends JpaRepository<ClipEntity, Long> {

    List<ClipEntity> findTop100ByOrderByStartedAtDesc();

    List<ClipEntity> findByStartedAtBefore(LocalDateTime cutoff);
}
